"""Ticker and benchmark search and creation at the HTTP seam, served by the
Instruments port (a `FakeInstruments` here)."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from asistrader.market_data.instruments.fake import FakeInstruments
from asistrader.models.db import Benchmark, Ticker

pytestmark = pytest.mark.usefixtures("signed_in")


@pytest.fixture
def instruments(fake_instruments: FakeInstruments) -> FakeInstruments:
    fake_instruments.add("SPY", name="SPDR S&P 500 ETF", instrument_type="etf", exchange="PCX")
    fake_instruments.add("SPOT", name="Spotify", instrument_type="stock", exchange="NYQ")
    fake_instruments.add("^SPX", name="S&P 500", instrument_type="index", exchange="SNP")
    fake_instruments.add("SPAXX", name="Fidelity Money Market", instrument_type="mutualfund")
    return fake_instruments


class TestTickerSearch:
    def test_suggests_stocks_and_etfs_only(self, client: TestClient, instruments) -> None:
        response = client.get("/api/tickers/search", params={"q": "sp"})

        assert response.status_code == 200
        assert response.json() == {
            "query": "sp",
            "suggestions": [
                {"symbol": "SPY", "name": "SPDR S&P 500 ETF", "exchange": "PCX", "type": "etf"},
                {"symbol": "SPOT", "name": "Spotify", "exchange": "NYQ", "type": "equity"},
            ],
        }

    def test_leaves_out_existing_tickers(
        self, client: TestClient, db_session: Session, instruments
    ) -> None:
        db_session.add(Ticker(symbol="SPY"))
        db_session.commit()

        suggestions = client.get("/api/tickers/search", params={"q": "sp"}).json()["suggestions"]

        assert [s["symbol"] for s in suggestions] == ["SPOT"]

    def test_an_unreachable_source_suggests_nothing(
        self, client: TestClient, instruments: FakeInstruments
    ) -> None:
        instruments.available = False

        response = client.get("/api/tickers/search", params={"q": "sp"})

        assert response.status_code == 200
        assert response.json()["suggestions"] == []


class TestBenchmarkSearch:
    def test_suggests_indexes_only(self, client: TestClient, instruments) -> None:
        response = client.get("/api/benchmarks/search", params={"q": "s"})

        assert response.status_code == 200
        assert response.json()["suggestions"] == [
            {"symbol": "^SPX", "name": "S&P 500", "exchange": "SNP", "type": "index"}
        ]

    def test_leaves_out_existing_benchmarks(
        self, client: TestClient, db_session: Session, instruments
    ) -> None:
        db_session.add(Benchmark(symbol="^SPX"))
        db_session.commit()

        assert client.get("/api/benchmarks/search", params={"q": "s"}).json()["suggestions"] == []


class TestCreation:
    def test_creating_a_ticker_copies_its_instrument_facts(
        self, client: TestClient, fake_instruments: FakeInstruments
    ) -> None:
        fake_instruments.add(
            "RHM.DE",
            name="Rheinmetall",
            currency="EUR",
            instrument_type="stock",
            listing_country="DE",
            price_hint=1,
        )

        response = client.post("/api/tickers", json={"symbol": " rhm.de "})

        assert response.status_code == 201, response.text
        ticker = response.json()["ticker"]
        assert (ticker["symbol"], ticker["name"], ticker["currency"], ticker["price_hint"]) == (
            "RHM.DE",
            "Rheinmetall",
            "EUR",
            1,
        )

    def test_an_unknown_ticker_symbol_is_rejected(self, client: TestClient) -> None:
        response = client.post("/api/tickers", json={"symbol": "NOPE"})

        assert response.status_code == 400
        assert response.json()["detail"] == "Invalid ticker symbol: NOPE"
        assert client.get("/api/tickers").json()["count"] == 0

    def test_a_ticker_is_rejected_while_the_source_is_unreachable(
        self, client: TestClient, fake_instruments: FakeInstruments
    ) -> None:
        fake_instruments.add("SPY", instrument_type="etf")
        fake_instruments.available = False

        response = client.post("/api/tickers", json={"symbol": "SPY"})

        # An outage, not an invalid symbol.
        assert response.status_code == 503
        assert response.json()["detail"].startswith("Market data is unavailable right now")
        assert client.get("/api/tickers").json()["count"] == 0

    def test_creating_a_benchmark_copies_its_name_and_currency(
        self, client: TestClient, fake_instruments: FakeInstruments
    ) -> None:
        fake_instruments.add("^STOXX50E", name="EURO STOXX 50", currency="EUR", instrument_type="index")

        response = client.post("/api/benchmarks", json={"symbol": "^stoxx50e"})

        assert response.status_code == 201, response.text
        benchmark = response.json()["benchmark"]
        assert (benchmark["symbol"], benchmark["name"], benchmark["currency"]) == (
            "^STOXX50E",
            "EURO STOXX 50",
            "EUR",
        )

    def test_tickers_and_benchmarks_are_listed_with_their_isin_tradingview_code_and_description(
        self, client: TestClient, fake_instruments: FakeInstruments
    ) -> None:
        fake_instruments.add(
            "SAN.MC", currency="EUR", tradingview_code="BME:SAN", isin="ES0113900J37", description="A bank."
        )
        fake_instruments.add("^IBEX", currency="EUR", instrument_type="index", tradingview_code="BME:IBC")
        assert client.post("/api/tickers", json={"symbol": "SAN.MC"}).status_code == 201
        assert client.post("/api/benchmarks", json={"symbol": "^IBEX"}).status_code == 201

        facts = ("tradingview_code", "isin", "description")
        [ticker] = client.get("/api/tickers").json()["tickers"]
        [benchmark] = client.get("/api/benchmarks").json()["benchmarks"]
        assert [ticker[f] for f in facts] == ["BME:SAN", "ES0113900J37", "A bank."]
        assert [benchmark[f] for f in facts] == ["BME:IBC", None, None]

    def test_an_unknown_benchmark_symbol_is_rejected(self, client: TestClient) -> None:
        response = client.post("/api/benchmarks", json={"symbol": "^NOPE"})

        assert response.status_code == 400
        assert response.json()["detail"] == "Invalid benchmark symbol: ^NOPE"
        assert client.get("/api/benchmarks").json()["count"] == 0
