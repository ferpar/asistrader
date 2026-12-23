"""With Quotes and Instruments set to `service`, the trade form's price, live
P&L prices, ticker and benchmark search and ticker creation are served by
the market-data service (a stubbed Tickbase here), and an outage fails only
the features that need it (ADR 0004, 0005). Prices carry the time Tickbase
took each Quote (ADR 0010)."""

from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from asistrader.market_data import wiring
from asistrader.market_data.instruments import ETF, INDEX, STOCK, InstrumentFacts
from asistrader.market_data.instruments.service import ServiceInstruments
from asistrader.market_data.quotes.service import ServiceQuotes
from asistrader.models.db import Ticker
from tests.test_market_data.tickbase_stub import TickbaseStub

pytestmark = pytest.mark.usefixtures("signed_in")


@pytest.fixture
def tickbase() -> Iterator[TickbaseStub]:
    stub = TickbaseStub()
    stub.given_instrument(
        InstrumentFacts("SPY", "SPDR S&P 500 ETF", "USD", ETF, "US", 2), exchange="PCX"
    )
    stub.given_instrument(InstrumentFacts("SPOT", "Spotify", "USD", STOCK, "US", 2), exchange="NYQ")
    stub.given_instrument(InstrumentFacts("^SPX", "S&P 500", "USD", INDEX, "US", 2), exchange="SNP")
    stub.given_quote("SPY", 600.5, "USD", as_of=datetime(2026, 12, 14, 9, 50, 3, tzinfo=UTC))
    stub.given_quote("^SPX", 6000.25, "USD")
    client = stub.client()
    previous = wiring.install(
        replace(
            wiring.current(),
            quotes=wiring.shared(ServiceQuotes(client)),
            instruments=wiring.shared(ServiceInstruments(client)),
        )
    )
    yield stub
    wiring.install(previous)


def test_the_trade_forms_price_comes_from_the_service(client: TestClient, tickbase) -> None:
    response = client.get("/api/tickers/spy/price")

    assert response.json() == {
        "symbol": "SPY", "price": 600.5, "currency": "USD", "valid": True,
        "kind": "quote", "as_of": "2026-12-14T09:50:03Z", "close_date": None,
    }


def test_live_prices_come_from_the_service(client: TestClient, tickbase) -> None:
    response = client.post("/api/tickers/prices", json={"symbols": ["SPY", "NOPE"]})

    assert response.json()["prices"] == {
        "SPY": {"price": 600.5, "currency": "USD", "valid": True, "as_of": "2026-12-14T09:50:03Z"},
        "NOPE": {"price": None, "currency": None, "valid": False, "as_of": None},
    }


def test_ticker_search_comes_from_the_service(client: TestClient, tickbase) -> None:
    response = client.get("/api/tickers/search", params={"q": "sp"})

    assert [s["symbol"] for s in response.json()["suggestions"]] == ["SPY", "SPOT"]


def test_benchmark_search_comes_from_the_service(client: TestClient, tickbase) -> None:
    response = client.get("/api/benchmarks/search", params={"q": "s"})

    assert [s["symbol"] for s in response.json()["suggestions"]] == ["^SPX"]
    assert tickbase.requests[-1].url.params.get_list("type") == ["index"]


def test_a_new_ticker_gets_a_copy_of_the_services_facts(
    client: TestClient, db_session: Session, tickbase
) -> None:
    response = client.post("/api/tickers", json={"symbol": "spy"})

    assert response.status_code == 201
    ticker = db_session.get(Ticker, "SPY")
    assert (
        ticker.name,
        ticker.currency,
        ticker.instrument_type,
        ticker.listing_country,
        ticker.price_hint,
    ) == ("SPDR S&P 500 ETF", "USD", ETF, "US", 2)


class TestWhileTheServiceIsDown:
    @pytest.fixture(autouse=True)
    def down(self, db_session: Session, tickbase: TickbaseStub) -> None:
        db_session.add(Ticker(symbol="SPOT", name="Spotify", currency="USD"))
        db_session.commit()
        tickbase.down = True

    def test_adding_a_ticker_says_market_data_is_unavailable(self, client: TestClient) -> None:
        response = client.post("/api/tickers", json={"symbol": "SPY"})

        assert response.status_code == 503
        assert "Market data is unavailable right now" in response.json()["detail"]
        assert "unreachable" in response.json()["detail"]

    def test_adding_a_benchmark_says_market_data_is_unavailable(self, client: TestClient) -> None:
        response = client.post("/api/benchmarks", json={"symbol": "^SPX"})

        assert response.status_code == 503

    def test_prices_are_unavailable_not_an_error(self, client: TestClient) -> None:
        assert client.get("/api/tickers/SPY/price").json()["valid"] is False
        prices = client.post("/api/tickers/prices", json={"symbols": ["SPY"]}).json()["prices"]
        assert prices == {"SPY": {"price": None, "currency": None, "valid": False, "as_of": None}}

    def test_search_suggests_nothing(self, client: TestClient) -> None:
        response = client.get("/api/tickers/search", params={"q": "sp"})

        assert response.status_code == 200
        assert response.json()["suggestions"] == []

    def test_the_rest_of_the_app_keeps_working(self, client: TestClient) -> None:
        tickers = client.get("/api/tickers")

        assert tickers.status_code == 200
        assert [t["symbol"] for t in tickers.json()["tickers"]] == ["SPOT"]
        assert client.get("/api/benchmarks").status_code == 200
        assert client.get("/api/trades").status_code == 200
