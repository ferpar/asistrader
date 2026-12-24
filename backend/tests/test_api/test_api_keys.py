"""API keys (#151): named, shown once, stored hashed, listed and revocable.

A key is sent on the same `Authorization: Bearer` path as an access token. A
`simulation` key is refused everywhere except an endpoint that admits a Player
(`get_player`), so it can't read bars, quotes, Portfolios or Trades (ADR 0011).
"""

import hashlib
import re
from collections.abc import Generator

import pytest
from sqlalchemy.exc import IntegrityError
from starlette.routing import Route
from fastapi import Depends
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from asistrader.auth.dependencies import Player, admits_players, get_player
from asistrader.main import app
from asistrader.mcp_server import endpoint as mcp
from asistrader.models.db import ApiKey, ApiKeyScope, User


def _create(client: TestClient, auth_headers: dict[str, str], name: str = "Claude") -> dict:
    response = client.post("/api/api-keys", json={"name": name}, headers=auth_headers)
    assert response.status_code == 201, response.text
    return response.json()


def _bearer(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


# --- Managing keys ---


def test_creating_a_key_shows_it_once_and_stores_only_its_hash(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    created = _create(client, auth_headers)

    assert created["api_key"]["name"] == "Claude"
    assert created["api_key"]["scope"] == "simulation"
    assert created["api_key"]["last_used_at"] is None
    key = created["key"]
    assert key.startswith("ast_")

    stored = db_session.query(ApiKey).one()
    assert stored.key_hash == hashlib.sha256(key.encode()).hexdigest()
    assert key not in {stored.key_hash, stored.name}

    listed = client.get("/api/api-keys", headers=auth_headers).json()["api_keys"]
    assert [k["name"] for k in listed] == ["Claude"]
    assert "key" not in listed[0]
    assert set(listed[0]) == {"id", "name", "scope", "created_at", "last_used_at"}


def test_names_are_trimmed_required_and_unique_among_live_keys(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    assert _create(client, auth_headers, "  Claude  ")["api_key"]["name"] == "Claude"
    blank = client.post("/api/api-keys", json={"name": "   "}, headers=auth_headers)
    assert blank.status_code == 422
    duplicate = client.post("/api/api-keys", json={"name": "Claude"}, headers=auth_headers)
    assert duplicate.status_code == 409


def test_a_revoked_name_can_be_used_again(client: TestClient, auth_headers: dict[str, str]) -> None:
    first = _create(client, auth_headers)
    client.delete(f"/api/api-keys/{first['api_key']['id']}", headers=auth_headers)
    _create(client, auth_headers)


def test_listing_shows_only_the_users_live_keys(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    other = User(id=2, email="other@example.com", hashed_password="x", is_active=True)
    db_session.add(other)
    db_session.add(ApiKey(user_id=2, name="Theirs", key_hash="h" * 64, scope=ApiKeyScope.SIMULATION))
    db_session.commit()
    kept = _create(client, auth_headers, "Kept")
    revoked = _create(client, auth_headers, "Revoked")
    client.delete(f"/api/api-keys/{revoked['api_key']['id']}", headers=auth_headers)

    listed = client.get("/api/api-keys", headers=auth_headers).json()["api_keys"]

    assert [k["id"] for k in listed] == [kept["api_key"]["id"]]


def test_revoking_another_users_key_is_not_found(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    db_session.add(User(id=2, email="other@example.com", hashed_password="x", is_active=True))
    theirs = ApiKey(user_id=2, name="Theirs", key_hash="h" * 64, scope=ApiKeyScope.SIMULATION)
    db_session.add(theirs)
    db_session.commit()

    response = client.delete(f"/api/api-keys/{theirs.id}", headers=auth_headers)

    assert response.status_code == 404
    db_session.refresh(theirs)
    assert theirs.revoked_at is None


def test_the_database_holds_live_names_unique(
    sample_user: User, db_session: Session
) -> None:
    def key(n: int, revoked: bool = False) -> ApiKey:
        return ApiKey(
            user_id=1,
            name="Claude",
            key_hash=str(n) * 64,
            scope=ApiKeyScope.SIMULATION,
            revoked_at=sample_user.created_at if revoked else None,
        )

    db_session.add_all([key(1, revoked=True), key(2, revoked=True), key(3)])
    db_session.commit()

    db_session.add(key(4))
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_a_key_cannot_manage_keys(client: TestClient, auth_headers: dict[str, str]) -> None:
    created = _create(client, auth_headers)
    key_headers = _bearer(created["key"])

    assert client.get("/api/api-keys", headers=key_headers).status_code == 403
    assert client.post("/api/api-keys", json={"name": "Minted"}, headers=key_headers).status_code == 403
    assert (
        client.delete(f"/api/api-keys/{created['api_key']['id']}", headers=key_headers).status_code
        == 403
    )


# --- A Player behind an endpoint that admits keys ---

PLAYER_PATH = "/api/test-only/player"


@pytest.fixture
def player_route() -> Generator[None, None, None]:
    """A stand-in for a Simulation endpoint: it depends on `get_player`."""

    @app.get(PLAYER_PATH)
    def whoami(player: Player = Depends(get_player)) -> dict:
        return {
            "user_id": player.user.id,
            "api_key_id": player.api_key_id,
            "name": player.name,
        }

    yield
    app.router.routes[:] = [
        r for r in app.router.routes if getattr(r, "path", None) != PLAYER_PATH
    ]


@pytest.mark.usefixtures("player_route")
def test_a_key_identifies_its_player(client: TestClient, auth_headers: dict[str, str]) -> None:
    created = _create(client, auth_headers)

    response = client.get(PLAYER_PATH, headers=_bearer(created["key"]))

    assert response.status_code == 200
    assert response.json() == {
        "user_id": 1,
        "api_key_id": created["api_key"]["id"],
        "name": "Claude",
    }


@pytest.mark.usefixtures("player_route")
def test_a_session_is_the_user_as_player(client: TestClient, auth_headers: dict[str, str]) -> None:
    response = client.get(PLAYER_PATH, headers=auth_headers)

    assert response.status_code == 200
    assert response.json() == {"user_id": 1, "api_key_id": None, "name": None}


@pytest.mark.usefixtures("player_route")
def test_using_a_key_records_when(client: TestClient, auth_headers: dict[str, str]) -> None:
    created = _create(client, auth_headers)

    client.get(PLAYER_PATH, headers=_bearer(created["key"]))

    listed = client.get("/api/api-keys", headers=auth_headers).json()["api_keys"]
    assert listed[0]["last_used_at"] is not None


@pytest.mark.usefixtures("player_route")
def test_a_revoked_key_is_refused(client: TestClient, auth_headers: dict[str, str]) -> None:
    created = _create(client, auth_headers)
    revoke = client.delete(f"/api/api-keys/{created['api_key']['id']}", headers=auth_headers)
    assert revoke.status_code == 204

    response = client.get(PLAYER_PATH, headers=_bearer(created["key"]))

    assert response.status_code == 401


@pytest.mark.usefixtures("player_route")
def test_an_unknown_key_is_refused(client: TestClient) -> None:
    response = client.get(PLAYER_PATH, headers=_bearer("ast_not-a-real-key"))
    assert response.status_code == 401


@pytest.mark.usefixtures("player_route")
def test_an_inactive_users_key_is_refused(
    client: TestClient, auth_headers: dict[str, str], sample_user: User, db_session: Session
) -> None:
    created = _create(client, auth_headers)
    sample_user.is_active = False
    db_session.commit()

    response = client.get(PLAYER_PATH, headers=_bearer(created["key"]))

    assert response.status_code == 401


# --- Default deny: a simulation key reaches no other endpoint ---


def _every_endpoint() -> list[tuple[str, str]]:
    """Every endpoint but the Simulation's, which admit Players."""
    endpoints = []
    for route in app.routes:
        if isinstance(route, APIRoute) and not admits_players(route):
            # Any value satisfies a path parameter: the refusal runs before it's used.
            path = re.sub(r"\{[^}]+\}", "1", route.path)
            endpoints.extend((method, path) for method in sorted(route.methods))
    return endpoints


ENDPOINTS = _every_endpoint()

# FastAPI's own docs pages: plain Starlette routes, serving no data.
DOCS_PATHS = {"/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc"}


def test_every_route_is_swept() -> None:
    """The sweep (and `refuse_api_keys`) only reach `APIRoute`s. A Mount, a
    sub-app, a websocket or static route is outside both, so it fails here
    until it's handled on purpose: it must enforce key scope itself. The one
    such route is the MCP server's (#156), which takes `simulation` keys
    only (`tests/test_mcp/test_mcp_endpoint.py`)."""
    for route in app.routes:
        if isinstance(route, APIRoute):
            continue
        if route.path == mcp.PATH:
            assert type(route) is Route and route.endpoint is mcp.endpoint, route
            continue
        assert type(route) is Route and route.path in DOCS_PATHS, route


def test_only_the_simulation_endpoints_admit_players() -> None:
    admitting = {
        (method, route.path)
        for route in app.routes
        if isinstance(route, APIRoute) and admits_players(route)
        for method in route.methods
    }
    assert admitting == {
        ("POST", "/api/simulations"),
        ("GET", "/api/simulations"),
        ("GET", "/api/simulations/{simulation_id}"),
        ("GET", "/api/simulations/{simulation_id}/radar"),
        ("POST", "/api/simulations/{simulation_id}/orders"),
        ("POST", "/api/simulations/{simulation_id}/orders/{order_id}/cancel"),
        ("GET", "/api/simulations/{simulation_id}/orders"),
        ("GET", "/api/simulations/{simulation_id}/transactions"),
        ("GET", "/api/simulations/{simulation_id}/portfolio"),
        ("POST", "/api/simulations/{simulation_id}/advance"),
        ("GET", "/api/simulations/{simulation_id}/reveal"),
        ("GET", "/api/simulations/{simulation_id}/performance"),
        ("GET", "/api/simulations/training-record"),
    }


def test_the_sweep_covers_the_whole_app() -> None:
    swept = {path for _, path in ENDPOINTS}
    for prefix in (
        "/api/market-data",
        "/api/tickers",
        "/api/trades",
        "/api/portfolios",
        "/api/baskets",
        "/api/fund",
        "/api/api-keys",
        "/api/auth",
        "/health",
    ):
        assert any(path.startswith(prefix) for path in swept), prefix


@pytest.fixture
def simulation_key(client: TestClient, auth_headers: dict[str, str]) -> str:
    return _create(client, auth_headers)["key"]


@pytest.mark.parametrize(("method", "path"), ENDPOINTS)
def test_a_simulation_key_is_refused_on_every_endpoint(
    client: TestClient, simulation_key: str, method: str, path: str
) -> None:
    response = client.request(method, path, headers=_bearer(simulation_key))
    assert response.status_code == 403, response.text


def test_a_session_still_reaches_the_endpoints(
    client: TestClient, auth_headers: dict[str, str], simulation_key: str
) -> None:
    assert client.get("/api/strategies", headers=auth_headers).status_code == 200
    assert client.get("/api/auth/me", headers=auth_headers).status_code == 200
