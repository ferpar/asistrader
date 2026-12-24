"""FastAPI authentication dependencies.

A bearer token is either an access token (a user's session) or an API key
(one of the user's AI agents, #151). API keys are refused by default: the
app-wide `refuse_api_keys` turns one away from every endpoint that doesn't
depend on `get_player`, so a new endpoint is closed to keys unless it asks for
a Player. The key management endpoints use `get_current_user`, so a key can't
mint keys.
"""

from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request, status
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from asistrader.auth.jwt import TokenError, decode_access_token
from asistrader.db.database import get_db
from asistrader.models.db import ApiKey, ApiKeyScope, User
from asistrader.services.api_key_service import (
    InvalidApiKeyError,
    authenticate_api_key,
    is_api_key,
)

security = HTTPBearer()

KEY_REFUSED = "An API key can't reach this endpoint"


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def _user_from_access_token(token: str, db: Session) -> User:
    try:
        payload = decode_access_token(token)
    except TokenError as e:
        raise _unauthorized(str(e))

    user_id = payload.get("user_id")
    if not user_id:
        raise _unauthorized("Invalid token payload")

    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise _unauthorized("User not found")

    if not user.is_active:
        raise _unauthorized("User is inactive")

    return user


def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
    db: Session = Depends(get_db),
) -> User:
    """
    FastAPI dependency to get the current authenticated user: a session's,
    from its access token. An API key is refused (403).

    Raises HTTPException 401 if:
    - Token is missing or invalid
    - User doesn't exist
    - User is not active
    """
    if is_api_key(credentials.credentials):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=KEY_REFUSED)
    return _user_from_access_token(credentials.credentials, db)


@dataclass(frozen=True)
class Player:
    """Who makes a Simulation's choices (GLOSSARY.md): the user, or one of the
    user's AI agents, each recorded on its own. An agent is the API key it
    plays with, under the key's name."""

    user: User
    api_key: ApiKey | None = None

    @property
    def api_key_id(self) -> int | None:
        return self.api_key.id if self.api_key else None

    @property
    def name(self) -> str | None:
        """The agent's name (its key's); None for the user themselves."""
        return self.api_key.name if self.api_key else None


def get_player(
    credentials: HTTPAuthorizationCredentials = Depends(security),
    db: Session = Depends(get_db),
) -> Player:
    """The Player behind a request: a session's user, or a `simulation` API key.

    Depending on this is what admits API keys to an endpoint (see
    `refuse_api_keys`), so only Simulation endpoints should. An unknown or
    revoked key is 401; a key of another scope is 403."""
    token = credentials.credentials
    if not is_api_key(token):
        return Player(user=_user_from_access_token(token, db))
    return player_from_api_key(token, db)


def player_from_api_key(key: str, db: Session) -> Player:
    """The agent behind a `simulation` API key: an unknown or revoked key, or
    an inactive user's, is 401; a key of another scope is 403. `get_player`
    and the MCP endpoint (`mcp_server`, which takes keys only) check keys
    with this."""
    try:
        api_key = authenticate_api_key(db, key)
    except InvalidApiKeyError as e:
        raise _unauthorized(str(e))
    if api_key.scope is not ApiKeyScope.SIMULATION:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=KEY_REFUSED)
    return Player(user=api_key.user_rel, api_key=api_key)


def _depends_on(dependant: Dependant, call: object) -> bool:
    return any(d.call is call or _depends_on(d, call) for d in dependant.dependencies)


def admits_players(route: APIRoute) -> bool:
    """Whether an endpoint admits API keys: it depends on `get_player`."""
    return _depends_on(route.dependant, get_player)


def bearer_token(authorization: str | None) -> str | None:
    """The token of an `Authorization: Bearer <token>` header, or None."""
    scheme, _, token = (authorization or "").partition(" ")
    return token.strip() if scheme.lower() == "bearer" and token.strip() else None


def refuse_api_keys(request: Request) -> None:
    """App-wide dependency: a request bearing an API key is refused (403) on
    every endpoint that doesn't admit Players, whether the key is valid or not
    and whether the endpoint needs a login at all. Default deny, so a
    `simulation` key reaches no bars, quotes, Portfolios or Trades (ADR 0011),
    including through an endpoint added later."""
    token = bearer_token(request.headers.get("Authorization"))
    if token is None or not is_api_key(token):
        return
    route = request.scope.get("route")
    if isinstance(route, APIRoute) and admits_players(route):
        return
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=KEY_REFUSED)
