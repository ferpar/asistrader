"""Basket import API: preview, then import all or nothing.

Into an existing Personal Basket (`/api/baskets/{id}/import[/preview]`) or as
a new one (`/api/baskets/import[/preview]`). Owner-only and Personal-only, as
the other Basket writes. Instruments are described through the fake
Instruments port; new tickers' history is tracked through the fake Coverage.
"""

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from asistrader.auth.jwt import create_access_token
from asistrader.auth.password import hash_password
from asistrader.market_data.coverage.fake import FakeCoverage
from asistrader.market_data.instruments.fake import FakeInstruments
from asistrader.models.db import Basket, BasketMember, Ticker, User
from asistrader.services.basket_service import MEMBER_HISTORY_DAYS

pytestmark = pytest.mark.usefixtures("signed_in")


@pytest.fixture
def market(fake_instruments: FakeInstruments) -> FakeInstruments:
    fake_instruments.add("NVDA", name="NVIDIA", listing_country="US", tradingview_code="NASDAQ:NVDA")
    fake_instruments.add(
        "SAN.MC", name="Santander", currency="EUR", listing_country="ES", tradingview_code="BME:SAN"
    )
    fake_instruments.add("MT.AS", name="ArcelorMittal", listing_country="NL", tradingview_code="EURONEXT:MT")
    fake_instruments.add("MT.PA", name="ArcelorMittal", listing_country="FR", tradingview_code="EURONEXT:MT")
    return fake_instruments


@pytest.fixture
def other_headers(db_session: Session) -> dict[str, str]:
    user = User(email="other@example.com", hashed_password=hash_password("password123"), is_active=True)
    db_session.add(user)
    db_session.commit()
    return {"Authorization": f"Bearer {create_access_token(user.id, user.email)}"}


def _personal(client: TestClient, name: str = "Mine", members: tuple[str, ...] = ()) -> int:
    basket = client.post("/api/baskets", json={"name": name}).json()
    for symbol in members:
        assert client.post(f"/api/baskets/{basket['id']}/members", json={"symbol": symbol}).status_code == 201
    return basket["id"]


def _curated(db: Session) -> int:
    db.add(Ticker(symbol="MSFT"))
    basket = Basket(kind="curated", name="Tech", slug="tech", members=[BasketMember(ticker="MSFT")])
    db.add(basket)
    db.commit()
    return basket.id


def _members(client: TestClient, basket_id: int) -> list[str]:
    return client.get(f"/api/baskets/{basket_id}").json()["members"]


def _tickers(client: TestClient) -> set[str]:
    return {t["symbol"] for t in client.get("/api/tickers").json()["tickers"]}


# --- Preview ---------------------------------------------------------------------


def test_the_preview_shows_each_entry_resolved_and_writes_nothing(
    client: TestClient, market: FakeInstruments
) -> None:
    basket_id = _personal(client)

    response = client.post(
        f"/api/baskets/{basket_id}/import/preview", json={"text": "nvda; BME:SAN\nEURONEXT:MT NOPE"}
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert [
        (e["input"], e["status"], e["symbol"], e["name"], e["market"], e["new"]) for e in body["entries"]
    ] == [
        ("nvda", "ok", "NVDA", "NVIDIA", "US", True),
        ("BME:SAN", "ok", "SAN.MC", "Santander", "ES", True),
        ("EURONEXT:MT", "ambiguous", None, None, None, False),
        ("NOPE", "unknown", None, None, None, False),
    ]
    assert body["entries"][2]["candidates"] == ["MT.AS", "MT.PA"]
    assert (body["to_add"], body["skipped"], body["blocked"]) == (2, 0, 2)
    assert _members(client, basket_id) == []
    assert _tickers(client) == set()


def test_the_preview_for_a_new_basket_has_no_members_to_skip(
    client: TestClient, market: FakeInstruments
) -> None:
    response = client.post("/api/baskets/import/preview", json={"text": "NVDA, NASDAQ:NVDA"})

    assert response.status_code == 200, response.text
    assert [e["status"] for e in response.json()["entries"]] == ["ok", "duplicate"]
    assert client.get("/api/baskets").json()["count"] == 0


def test_text_without_entries_is_a_bad_request(client: TestClient) -> None:
    response = client.post("/api/baskets/import/preview", json={"text": " ;, \n"})

    assert response.status_code == 400
    assert "No symbols" in response.json()["detail"]


# --- Import into an existing Basket ------------------------------------------------


def test_import_adds_every_new_member_and_skips_the_existing_ones(
    client: TestClient, db_session: Session, market: FakeInstruments, fake_coverage: FakeCoverage
) -> None:
    db_session.add(Ticker(symbol="NVDA", name="NVIDIA"))
    db_session.commit()
    basket_id = _personal(client, members=("NVDA",))

    response = client.post(f"/api/baskets/{basket_id}/import", json={"text": "NASDAQ:NVDA, BME:SAN"})

    assert response.status_code == 200, response.text
    body = response.json()
    assert [e["status"] for e in body["entries"]] == ["duplicate", "ok"]
    assert (body["added"], body["skipped"], body["blocked"]) == (1, 1, 0)
    assert body["basket"]["members"] == ["NVDA", "SAN.MC"]
    assert body["basket"]["member_markets"]["SAN.MC"] == "ES"
    assert _members(client, basket_id) == ["NVDA", "SAN.MC"]
    # The new ticker is stored from its facts and its history tracked, as by hand.
    san = db_session.get(Ticker, "SAN.MC")
    assert (san.name, san.currency, san.tradingview_code) == ("Santander", "EUR", "BME:SAN")
    since = date.today() - timedelta(days=MEMBER_HISTORY_DAYS)
    assert fake_coverage.calls == [(("SAN.MC",), (), since)]


def test_any_unresolved_entry_refuses_the_whole_import(
    client: TestClient, market: FakeInstruments, fake_coverage: FakeCoverage
) -> None:
    basket_id = _personal(client)

    response = client.post(f"/api/baskets/{basket_id}/import", json={"text": "NVDA BME:SAN EURONEXT:MT"})

    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["added"], body["blocked"], body["basket"]) == (0, 1, None)
    assert [e["status"] for e in body["entries"]] == ["ok", "ok", "ambiguous"]
    assert _members(client, basket_id) == []
    assert _tickers(client) == set()
    assert fake_coverage.calls == []


def test_an_import_of_only_existing_members_adds_nothing(
    client: TestClient, db_session: Session, market: FakeInstruments
) -> None:
    db_session.add(Ticker(symbol="NVDA"))
    db_session.commit()
    basket_id = _personal(client, members=("NVDA",))

    body = client.post(f"/api/baskets/{basket_id}/import", json={"text": "NVDA"}).json()

    assert (body["added"], body["skipped"], body["basket"]["members"]) == (0, 1, ["NVDA"])


def test_curated_baskets_cannot_be_imported_into(
    client: TestClient, db_session: Session, market: FakeInstruments
) -> None:
    curated = _curated(db_session)

    preview = client.post(f"/api/baskets/{curated}/import/preview", json={"text": "NVDA"})
    commit = client.post(f"/api/baskets/{curated}/import", json={"text": "NVDA"})

    assert (preview.status_code, commit.status_code) == (403, 403)
    assert _members(client, curated) == ["MSFT"]


def test_another_users_basket_is_not_found(
    client: TestClient, market: FakeInstruments, other_headers: dict[str, str]
) -> None:
    basket_id = _personal(client)

    preview = client.post(f"/api/baskets/{basket_id}/import/preview", json={"text": "NVDA"}, headers=other_headers)
    commit = client.post(f"/api/baskets/{basket_id}/import", json={"text": "NVDA"}, headers=other_headers)

    assert (preview.status_code, commit.status_code) == (404, 404)
    assert _members(client, basket_id) == []


# --- Import as a new Basket --------------------------------------------------------


def test_a_new_basket_is_created_with_its_members(
    client: TestClient, market: FakeInstruments, fake_coverage: FakeCoverage
) -> None:
    response = client.post(
        "/api/baskets/import",
        json={"name": "Imported", "description": "From TradingView", "text": "NASDAQ:NVDA,BME:SAN"},
    )

    assert response.status_code == 200, response.text
    basket = response.json()["basket"]
    assert (basket["kind"], basket["name"], basket["description"]) == ("personal", "Imported", "From TradingView")
    assert basket["members"] == ["NVDA", "SAN.MC"]
    assert [b["name"] for b in client.get("/api/baskets").json()["baskets"]] == ["Imported"]
    assert fake_coverage.calls[0][0] == ("NVDA", "SAN.MC")


def test_no_basket_is_created_when_an_entry_is_unknown(
    client: TestClient, market: FakeInstruments
) -> None:
    body = client.post("/api/baskets/import", json={"name": "Imported", "text": "NVDA NOPE"}).json()

    assert (body["basket"], body["blocked"]) == (None, 1)
    assert client.get("/api/baskets").json()["count"] == 0
    assert _tickers(client) == set()


def test_a_name_already_taken_is_refused_before_resolving(
    client: TestClient, market: FakeInstruments
) -> None:
    _personal(client, "Imported")
    market.lookups.clear()

    response = client.post("/api/baskets/import", json={"name": "imported", "text": "NVDA"})

    assert response.status_code == 409
    assert market.lookups == []
