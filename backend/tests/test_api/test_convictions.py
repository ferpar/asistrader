"""API tests for Conviction: a user's dated -2..+2 rating of an instrument."""

from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from asistrader.auth.jwt import create_access_token
from asistrader.auth.password import hash_password
from asistrader.models.db import Conviction, Ticker, User
from asistrader.services.conviction_service import set_conviction


def _set(client: TestClient, headers: dict[str, str], symbol: str, value: int | None) -> dict:
    response = client.put(f"/api/convictions/{symbol}", headers=headers, json={"value": value})
    assert response.status_code == 200, response.text
    return response.json()["conviction"]


def _list(client: TestClient, headers: dict[str, str]) -> dict[str, dict]:
    response = client.get("/api/convictions", headers=headers)
    assert response.status_code == 200, response.text
    return {c["symbol"]: c for c in response.json()["convictions"]}


def _other_user_headers(db_session: Session) -> dict[str, str]:
    other = User(
        email="other@example.com",
        hashed_password=hash_password("password123"),
        is_active=True,
    )
    db_session.add(other)
    db_session.commit()
    return {"Authorization": f"Bearer {create_access_token(other.id, other.email)}"}


def test_requires_authentication(client: TestClient) -> None:
    assert client.get("/api/convictions").status_code == 401
    assert client.put("/api/convictions/ASML", json={"value": 1}).status_code == 401


def test_none_set_lists_nothing(client: TestClient, auth_headers: dict[str, str]) -> None:
    assert _list(client, auth_headers) == {}


def test_set_conviction(
    client: TestClient, auth_headers: dict[str, str], sample_ticker: Ticker
) -> None:
    conviction = _set(client, auth_headers, "ASML", 1)

    assert conviction["symbol"] == "ASML"
    assert conviction["value"] == 1
    assert conviction["set_at"] is not None
    assert [e["value"] for e in conviction["history"]] == [1]
    assert _list(client, auth_headers)["ASML"]["value"] == 1


def test_symbol_is_matched_case_insensitively(
    client: TestClient, auth_headers: dict[str, str], sample_ticker: Ticker
) -> None:
    assert _set(client, auth_headers, "asml", -1)["symbol"] == "ASML"


def test_change_appends_and_latest_wins(
    client: TestClient, auth_headers: dict[str, str], sample_ticker: Ticker, db_session: Session
) -> None:
    _set(client, auth_headers, "ASML", -1)
    conviction = _set(client, auth_headers, "ASML", 2)

    assert conviction["value"] == 2
    # History newest first.
    assert [e["value"] for e in conviction["history"]] == [2, -1]
    assert db_session.query(Conviction).count() == 2


def test_clear_is_a_dated_entry_with_no_value(
    client: TestClient, auth_headers: dict[str, str], sample_ticker: Ticker
) -> None:
    _set(client, auth_headers, "ASML", 1)
    conviction = _set(client, auth_headers, "ASML", None)

    assert conviction["value"] is None
    assert [e["value"] for e in conviction["history"]] == [None, 1]
    assert all(e["set_at"] for e in conviction["history"])
    # A cleared instrument still lists, with its history.
    listed = _list(client, auth_headers)["ASML"]
    assert listed["value"] is None
    assert len(listed["history"]) == 2


def test_setting_the_same_value_adds_no_entry(
    client: TestClient, auth_headers: dict[str, str], sample_ticker: Ticker
) -> None:
    _set(client, auth_headers, "ASML", 1)
    conviction = _set(client, auth_headers, "ASML", 1)
    assert len(conviction["history"]) == 1


def test_clearing_with_nothing_set_adds_no_entry(
    client: TestClient, auth_headers: dict[str, str], sample_ticker: Ticker
) -> None:
    conviction = _set(client, auth_headers, "ASML", None)
    assert conviction["value"] is None
    assert conviction["history"] == []


def test_history_is_dated_newest_first(
    client: TestClient, auth_headers: dict[str, str], sample_ticker: Ticker, db_session: Session
) -> None:
    set_conviction(db_session, 1, "ASML", -1, now=datetime(2026, 11, 12, 9, 0, tzinfo=timezone.utc))
    set_conviction(db_session, 1, "ASML", 1, now=datetime(2026, 12, 3, 9, 0, tzinfo=timezone.utc))

    history = _list(client, auth_headers)["ASML"]["history"]
    assert [(e["value"], e["set_at"][:10]) for e in history] == [
        (1, "2026-12-03"),
        (-1, "2026-11-12"),
    ]


@pytest.mark.parametrize("value", [3, -3, 1.5, "1", True])
def test_value_out_of_range_is_rejected(
    client: TestClient, auth_headers: dict[str, str], sample_ticker: Ticker, value: object
) -> None:
    response = client.put("/api/convictions/ASML", headers=auth_headers, json={"value": value})
    assert response.status_code == 422
    assert _list(client, auth_headers) == {}


def test_missing_value_is_rejected(
    client: TestClient, auth_headers: dict[str, str], sample_ticker: Ticker
) -> None:
    response = client.put("/api/convictions/ASML", headers=auth_headers, json={})
    assert response.status_code == 422


def test_unknown_instrument_returns_404(client: TestClient, auth_headers: dict[str, str]) -> None:
    response = client.put("/api/convictions/NOPE", headers=auth_headers, json={"value": 1})
    assert response.status_code == 404


def test_convictions_are_per_user(
    client: TestClient, auth_headers: dict[str, str], sample_ticker: Ticker, db_session: Session
) -> None:
    """Another user's Conviction for the same instrument is never visible."""
    _set(client, auth_headers, "ASML", 2)
    other = _other_user_headers(db_session)

    assert _list(client, other) == {}

    theirs = _set(client, other, "ASML", -2)
    # Their history starts fresh: mine isn't part of it.
    assert [e["value"] for e in theirs["history"]] == [-2]

    mine = _list(client, auth_headers)["ASML"]
    assert mine["value"] == 2
    assert [e["value"] for e in mine["history"]] == [2]
