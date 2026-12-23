"""With Bars, Splits and Coverage set to `service`, the radar, Basket
Indexes, Portfolio values and history and SL/TP detection run on the
market-data service's data (a stubbed Tickbase here), answering as Yahoo mode
does on the same data; a new Basket member or a Buy of a new ticker shows its
history straight away; and an outage fails those features with a 503 that
says so (ADR 0004, 0005)."""

from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from asistrader.market_data import wiring
from asistrader.market_data.bars import Bar
from asistrader.market_data.bars.service import ServiceBars
from asistrader.market_data.bars.yahoo import YahooBars
from asistrader.market_data.coverage.service import ServiceCoverage
from asistrader.market_data.coverage.yahoo import YahooCoverage
from asistrader.market_data.instruments import ETF, INDEX, STOCK, InstrumentFacts
from asistrader.market_data.instruments.service import ServiceInstruments
from asistrader.market_data.splits.service import ServiceSplits
from asistrader.market_data.splits.yahoo import YahooSplits
from asistrader.models.db import (
    Basket,
    BasketMember,
    Benchmark,
    BenchmarkMarketData,
    MarketData,
    Ticker,
    TickerSplit,
    Trade,
)
from tests.test_market_data.tickbase_stub import TickbaseStub

pytestmark = pytest.mark.usefixtures("signed_in")

DAYS = [date(2025, 1, d) for d in (13, 14, 15, 16, 17, 20, 21, 22)]

# (symbol, day, raw close, adjusted close): SPY pays a dividend, so its
# adjusted closes sit below its raw ones; ASML splits 2-for-1 on the 17th.
CLOSES: dict[str, list[tuple[float, float]]] = {
    "SPY": [(100 + i, 99 + i) for i in range(len(DAYS))],
    "QQQ": [(200 - i, 200 - i) for i in range(len(DAYS))],
    "ASML": [(100.0, 100.0), (100.0, 100.0), (98.0, 98.0), (96.0, 96.0), (92.0, 92.0), (91.0, 91.0), (94.0, 94.0), (97.0, 97.0)],
}
ASML_LOWS = {date(2025, 1, 17): 90.0}
SPLIT = ("ASML", date(2025, 1, 17), Decimal("2"))
INDEX_CLOSES = [4000.0 + 10 * i for i in range(len(DAYS))]


def _bar(day: date, close: float, adj: float, low: float | None = None) -> Bar:
    return Bar(day, close, close + 1, low if low is not None else close - 1, close, adj, 1000.0)


def _bars(symbol: str) -> list[Bar]:
    lows = ASML_LOWS if symbol == "ASML" else {}
    return [_bar(d, c, a, lows.get(d)) for d, (c, a) in zip(DAYS, CLOSES[symbol])]


def _index_bars() -> list[Bar]:
    return [_bar(d, c, c) for d, c in zip(DAYS, INDEX_CLOSES)]


@pytest.fixture
def tickbase() -> TickbaseStub:
    stub = TickbaseStub()
    for symbol in CLOSES:
        stub.given_bars(symbol, _bars(symbol))
        stub.given_instrument(InstrumentFacts(symbol, symbol, "USD", ETF if symbol != "ASML" else STOCK, "US", 2))
    stub.given_bars("^GSPC", _index_bars())
    stub.given_instrument(InstrumentFacts("^GSPC", "S&P 500", "USD", INDEX, "US", 2))
    symbol, day, ratio = SPLIT
    stub.given_split(symbol, day, float(ratio))
    return stub


@pytest.fixture
def same_data_stored(db_session: Session) -> None:
    """Yahoo mode's copy of the same data, in AsisTrader's tables."""
    for symbol in CLOSES:
        for b in _bars(symbol):
            db_session.add(
                MarketData(
                    ticker=symbol, date=b.date, open=b.open, high=b.high, low=b.low,
                    close=b.close, adj_close=b.adj_close, volume=b.volume,
                )
            )
    db_session.add(Benchmark(symbol="^GSPC"))
    db_session.add_all(
        BenchmarkMarketData(benchmark="^GSPC", date=b.date, open=b.open, high=b.high, low=b.low, close=b.close, volume=b.volume)
        for b in _index_bars()
    )
    symbol, day, ratio = SPLIT
    db_session.add(TickerSplit(ticker=symbol, date=day, ratio=ratio))
    db_session.commit()


@pytest.fixture
def tickers(db_session: Session) -> None:
    for symbol in CLOSES:
        if db_session.get(Ticker, symbol) is None:
            db_session.add(Ticker(symbol=symbol, currency="USD", price_hint=2))
    db_session.commit()


@pytest.fixture
def mode(tickbase: TickbaseStub) -> Iterator[Callable[[str], None]]:
    """Switch Bars, Splits and Coverage (and Instruments) between `yahoo`
    and `service` mid-test."""
    client = tickbase.client()
    service = {
        "bars": wiring.shared(ServiceBars(client)),
        "splits": wiring.shared(ServiceSplits(client)),
        "coverage": lambda db: ServiceCoverage(client, db),
        "instruments": wiring.shared(ServiceInstruments(client)),
    }
    yahoo = {"bars": YahooBars, "splits": YahooSplits, "coverage": YahooCoverage}
    previous = wiring.current()

    def use(name: str) -> None:
        wiring.install(replace(previous, **(service if name == "service" else yahoo)))

    yield use
    wiring.install(previous)


@pytest.fixture
def service_mode(mode: Callable[[str], None]) -> None:
    mode("service")


def _both_modes(mode: Callable[[str], None], read: Callable[[], object]) -> tuple[object, object]:
    mode("yahoo")
    in_yahoo_mode = read()
    mode("service")
    return in_yahoo_mode, read()


def _ok(response) -> dict:
    assert response.status_code == 200, response.text
    return response.json()


# ── The same answers as Yahoo mode on the same data ──


@pytest.mark.usefixtures("same_data_stored", "tickers")
def test_the_radar_reads_the_services_raw_and_adjusted_closes(
    client: TestClient, mode, tickbase: TickbaseStub
) -> None:
    def radar() -> dict:
        body = {"symbols": ["SPY", "qqq", "^GSPC"], "start_date": "2025-01-14"}
        return _ok(client.post("/api/market-data/bulk", json=body))

    in_yahoo_mode, in_service_mode = _both_modes(mode, radar)

    assert in_service_mode == in_yahoo_mode
    assert _paths(tickbase) == {"/v1/bars/query"}
    spy = in_service_mode["data"]["SPY"]
    assert spy["close"][0] == 101 and spy["adj_close"][0] == 100


@pytest.mark.usefixtures("same_data_stored", "tickers")
def test_a_basket_index_measures_the_services_adjusted_closes(
    client: TestClient, db_session: Session, mode, tickbase: TickbaseStub
) -> None:
    basket = Basket(kind="curated", name="Index ETFs", slug="index-etfs", members=[BasketMember(ticker="SPY"), BasketMember(ticker="QQQ")])
    db_session.add(basket)
    db_session.commit()

    in_yahoo_mode, in_service_mode = _both_modes(
        mode, lambda: _ok(client.get(f"/api/baskets/{basket.id}/index", params={"start_date": DAYS[0].isoformat()}))
    )

    assert in_service_mode == in_yahoo_mode
    assert _paths(tickbase) == {"/v1/bars/query"}
    assert in_service_mode["close"][0] == 100


@pytest.mark.usefixtures("same_data_stored", "tickers")
def test_portfolio_values_and_history_follow_the_services_closes_and_splits(
    client: TestClient, mode, tickbase: TickbaseStub
) -> None:
    pid = _ok_created(client.post("/api/portfolios", json={"name": "US", "currency": "USD"}))["portfolio"]["id"]
    for symbol, units in (("SPY", 10), ("ASML", 5)):
        _ok_created(
            client.post(
                f"/api/portfolios/{pid}/transactions",
                json={"kind": "buy", "date": "2025-01-13", "ticker": symbol, "units": units, "price": 100, "fees": 0},
            )
        )

    def values() -> tuple[dict, dict]:
        history = _ok(client.get(f"/api/portfolios/{pid}/history", params={"to": "2025-01-22"}))
        summary = _ok(client.get(f"/api/portfolios/{pid}/summary", params={"on": "2025-01-22"}))
        return history, summary

    in_yahoo_mode, in_service_mode = _both_modes(mode, values)

    assert in_service_mode == in_yahoo_mode
    assert {"/v1/bars/query", "/v1/splits"} <= _paths(tickbase)
    history, _ = in_service_mode
    # 10 SPY at 107 plus ASML's 5 units, split into 10, at 97.
    assert history["portfolio_value"][-1] == pytest.approx(10 * 107 + 10 * 97)


@pytest.mark.usefixtures("same_data_stored")
def test_sl_tp_detection_scans_the_services_bars(
    client: TestClient, mode, sample_trade: Trade, tickbase: TickbaseStub, db_session: Session
) -> None:
    # Started on ASML's Split day, so no Split Adjustment rewrites it: the
    # fixture's bars aren't restated for that Split.
    sample_trade.date_planned = sample_trade.date_actual = SPLIT[1]
    db_session.commit()

    def detect() -> dict:
        return _ok(client.post("/api/trades/detect-hits"))

    in_yahoo_mode, in_service_mode = _both_modes(mode, detect)

    assert in_service_mode == in_yahoo_mode
    # Splits too: detection applies Split Adjustments before it scans (ADR 0009).
    assert _paths(tickbase) == {"/v1/bars/query", "/v1/splits"}
    [alert] = in_service_mode["sltp_alerts"]
    assert (alert["level_key"], alert["hit_date"]) == ("sl", "2025-01-17")


# ── New instruments show straight away ──


def _recent_bars() -> list[Bar]:
    day, out = date.today() - timedelta(days=14), []
    while day < date.today():
        if day.weekday() < 5:
            out.append(_bar(day, 50.0 + len(out), 50.0 + len(out)))
        day += timedelta(days=1)
    return out


@pytest.mark.usefixtures("service_mode")
def test_a_new_basket_member_shows_its_history_straight_away(
    client: TestClient, db_session: Session, tickbase: TickbaseStub
) -> None:
    listed = _recent_bars()
    tickbase.list_instrument(InstrumentFacts("NEWCO", "New Co", "USD", STOCK, "US", 2), listed)
    basket_id = _ok_created(client.post("/api/baskets", json={"name": "Picks"}))["id"]

    response = client.post(f"/api/baskets/{basket_id}/members", json={"symbol": "newco"})

    assert response.status_code == 201, response.text
    assert db_session.get(Ticker, "NEWCO").name == "New Co"
    stored = _ok(client.get("/api/market-data/NEWCO"))
    assert [row["date"] for row in stored["data"]] == [b.date.isoformat() for b in listed]
    index = _ok(client.get(f"/api/baskets/{basket_id}/index", params={"start_date": listed[0].date.isoformat()}))
    assert len(index["dates"]) == len(listed)


@pytest.mark.usefixtures("service_mode")
def test_a_buy_of_a_new_ticker_shows_its_history_straight_away(
    client: TestClient, tickbase: TickbaseStub
) -> None:
    listed = _recent_bars()
    tickbase.list_instrument(InstrumentFacts("NEWCO", "New Co", "USD", STOCK, "US", 2), listed)
    pid = _ok_created(client.post("/api/portfolios", json={"name": "US", "currency": "USD"}))["portfolio"]["id"]

    _ok_created(
        client.post(
            f"/api/portfolios/{pid}/transactions",
            json={"kind": "buy", "date": listed[0].date.isoformat(), "ticker": "NEWCO", "units": 2, "price": 50, "fees": 0},
        )
    )

    history = _ok(client.get(f"/api/portfolios/{pid}/history", params={"to": listed[-1].date.isoformat()}))
    assert history["portfolio_value"][-1] == pytest.approx(2 * listed[-1].close)


@pytest.mark.usefixtures("service_mode", "tickers")
def test_the_sync_tracks_on_the_service_and_refreshes_the_facts_copy(
    client: TestClient, db_session: Session, tickbase: TickbaseStub
) -> None:
    response = client.post("/api/market-data/sync-all", json={"start_date": "2025-01-13", "symbols": ["SPY"]})

    assert _ok(response)["errors"] == {}
    assert [r.url.path for r in tickbase.requests][:2] == ["/v1/instruments/track", "/v1/instruments"]
    db_session.expire_all()
    assert db_session.get(Ticker, "SPY").name == "SPY"


# ── While the service is down ──


@pytest.mark.usefixtures("service_mode")
class TestWhileTheServiceIsDown:
    @pytest.fixture(autouse=True)
    def down(self, tickbase: TickbaseStub) -> None:
        tickbase.down = True

    def test_the_radar_says_market_data_is_unavailable(self, client: TestClient) -> None:
        response = client.post("/api/market-data/bulk", json={"symbols": ["SPY"], "start_date": "2025-01-14"})

        assert response.status_code == 503
        assert "Market data is unavailable right now" in response.json()["detail"]

    def test_detection_says_market_data_is_unavailable(self, client: TestClient, sample_trade: Trade) -> None:
        assert client.post("/api/trades/detect-hits").status_code == 503

    def test_the_sync_reports_every_symbol_failed(self, client: TestClient) -> None:
        response = client.post("/api/market-data/sync-all", json={"start_date": "2025-01-13", "symbols": ["SPY", "QQQ"]})

        assert set(_ok(response)["errors"]) == {"SPY", "QQQ"}

    def test_the_rest_of_the_app_keeps_working(self, client: TestClient) -> None:
        assert client.get("/api/tickers").status_code == 200
        assert client.get("/api/trades").status_code == 200


def _paths(tickbase: TickbaseStub) -> set[str]:
    return {r.url.path for r in tickbase.requests}


def _ok_created(response) -> dict:
    assert response.status_code == 201, response.text
    return response.json()
