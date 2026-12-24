"""The `/mcp` endpoint (#156): outside FastAPI's dependencies, it checks API
keys itself. Keys only (`simulation` scope): no key, a user's session, an
unknown, revoked or inactive user's key is 401; another scope is 403."""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from asistrader.auth import dependencies
from asistrader.models.db import User

JSON_RPC_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
LIST_TOOLS = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}


def _key(client: TestClient, auth_headers: dict[str, str]) -> dict:
    response = client.post("/api/api-keys", json={"name": "Claude"}, headers=auth_headers)
    assert response.status_code == 201, response.text
    return response.json()


def _list_tools(client: TestClient, authorization: str | None):
    headers = dict(JSON_RPC_HEADERS)
    if authorization is not None:
        headers["Authorization"] = authorization
    return client.post("/mcp", json=LIST_TOOLS, headers=headers)


def test_a_simulation_key_lists_the_tools(client: TestClient, auth_headers: dict[str, str]) -> None:
    key = _key(client, auth_headers)["key"]

    response = _list_tools(client, f"Bearer {key}")

    assert response.status_code == 200, response.text
    names = {tool["name"] for tool in response.json()["result"]["tools"]}
    assert {
        "start_simulation",
        "get_simulation",
        "list_simulations",
        "get_radar",
        "get_card",
        "get_bars",
        "place_buy",
        "place_sell",
        "cancel_order",
        "list_orders",
        "list_transactions",
        "get_portfolio",
        "advance",
        "get_reveal",
    } <= names


def test_no_key_is_refused(client: TestClient) -> None:
    response = _list_tools(client, None)
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"


def test_a_users_session_is_refused(client: TestClient, auth_headers: dict[str, str]) -> None:
    assert _list_tools(client, auth_headers["Authorization"]).status_code == 401


def test_an_unknown_key_is_refused(client: TestClient) -> None:
    assert _list_tools(client, "Bearer ast_not-a-real-key").status_code == 401


def test_a_revoked_key_is_refused(client: TestClient, auth_headers: dict[str, str]) -> None:
    created = _key(client, auth_headers)
    assert client.delete(f"/api/api-keys/{created['api_key']['id']}", headers=auth_headers).status_code == 204

    assert _list_tools(client, f"Bearer {created['key']}").status_code == 401


def test_an_inactive_users_key_is_refused(
    client: TestClient, auth_headers: dict[str, str], sample_user: User, db_session: Session
) -> None:
    key = _key(client, auth_headers)["key"]
    sample_user.is_active = False
    db_session.commit()

    assert _list_tools(client, f"Bearer {key}").status_code == 401


def test_a_key_of_another_scope_is_forbidden(
    client: TestClient, auth_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    key = _key(client, auth_headers)["key"]
    # `simulation` is the only scope there is: make it some other one.
    monkeypatch.setattr(dependencies, "ApiKeyScope", SimpleNamespace(SIMULATION=object()))

    assert _list_tools(client, f"Bearer {key}").status_code == 403
