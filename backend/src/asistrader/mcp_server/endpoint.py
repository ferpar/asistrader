"""The `/mcp` endpoint (#156, ADR 0011): the MCP server over streamable
HTTP, stateless, answering in JSON.

It is a plain Starlette route, outside FastAPI's dependencies, so the
app-wide `refuse_api_keys` doesn't reach it: it enforces key scope itself.
It takes **API keys only**, sent as `Authorization: Bearer ast_...`, checked
as `get_player` checks them (`player_from_api_key`): no key, or a user's
access token, is 401; an unknown or revoked key, or an inactive user's, is
401; a key of another scope is 403. A user plays through the web app, not
here. The authenticated key's id goes on the request's scope
(`server.API_KEY_SCOPE`), where the tools find their Player.

Requests go to the MCP SDK's streamable HTTP app (`MCPServer.streamable_http_app`,
which serves `PATH` too), whose lifespan runs its session manager: it runs
for the app's lifetime (`running`, in the app's lifespan), a new one each
time, since a session manager runs only once.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import anyio.to_thread
from fastapi import HTTPException
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import Receive, Scope, Send

from asistrader.auth.dependencies import bearer_token, player_from_api_key
from asistrader.mcp_server import server as tools
from asistrader.services.api_key_service import is_api_key

PATH = "/mcp"
KEY_REQUIRED = "The MCP endpoint takes a simulation API key: Authorization: Bearer ast_..."


def _authenticate(key: str) -> int:
    """The id of the `simulation` key `key`; raises its 401 or 403."""
    db = tools.session_factory()
    try:
        player = player_from_api_key(key, db)
        if player.api_key is None:
            raise HTTPException(status_code=401, detail=KEY_REQUIRED, headers={"WWW-Authenticate": "Bearer"})
        return player.api_key.id
    finally:
        db.close()


class McpEndpoint:
    """The ASGI app served at `PATH`."""

    def __init__(self) -> None:
        self._app: Starlette | None = None

    @asynccontextmanager
    async def running(self) -> AsyncIterator[None]:
        """Serve MCP requests while this is entered (the app's lifespan)."""
        mcp_app = tools.server.streamable_http_app(
            streamable_http_path=PATH,
            stateless_http=True,
            json_response=True,
            # Every request carries a key, so the SDK's DNS rebinding check (a
            # guard for unauthenticated local servers) would only refuse the
            # deployed host.
            transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
        )
        async with mcp_app.router.lifespan_context(mcp_app):
            self._app = mcp_app
            try:
                yield
            finally:
                self._app = None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        token = bearer_token(Headers(scope=scope).get("authorization"))
        if token is None or not is_api_key(token):
            refused = JSONResponse({"detail": KEY_REQUIRED}, status_code=401, headers={"WWW-Authenticate": "Bearer"})
            await refused(scope, receive, send)
            return
        try:
            key_id = await anyio.to_thread.run_sync(_authenticate, token)
        except HTTPException as e:
            await JSONResponse({"detail": e.detail}, status_code=e.status_code, headers=e.headers)(scope, receive, send)
            return
        if self._app is None:
            await JSONResponse({"detail": "The MCP server isn't running"}, status_code=503)(scope, receive, send)
            return
        await self._app({**scope, tools.API_KEY_SCOPE: key_id}, receive, send)


endpoint = McpEndpoint()
