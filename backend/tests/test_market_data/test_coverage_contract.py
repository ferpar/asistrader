"""The Coverage contract: what every Coverage adapter must do (ADR 0005).

Each adapter is driven through a harness that knows how to make its source
(the market) know an instrument (`list_instrument`, `list_index`) or a
currency's rate (`list_rate`), or fail for one (`fail`), or rate-limit it
(`throttle`). The assertions read
what was tracked through the Bars, FX and Instruments adapters that go with
it (`harness.bars`, `harness.fx`, `harness.instruments`), so they hold
for every adapter alike. The Yahoo adapter's yfinance is an in-memory market
and it writes the test database's tables; the service adapter tracks on a
stubbed Tickbase (`tickbase_stub`) — no network.

Not every source counts what tracking stored: Tickbase doesn't say, so the
service adapter's `stored` is always 0 (`counts_stored`).

To add an adapter, add a harness and list it in `ADAPTERS`.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from datetime import date

import pandas as pd
import pytest
from sqlalchemy.orm import Session
from yfinance.exceptions import YFRateLimitError

from asistrader.market_data.bars import Bar
from asistrader.market_data.bars.yahoo import YahooBars
from asistrader.market_data.coverage import Coverage, TrackStatus
from asistrader.market_data.bars.service import ServiceBars
from asistrader.market_data.coverage.fake import FakeCoverage
from asistrader.market_data.coverage.service import ServiceCoverage
from asistrader.market_data.coverage.yahoo import YahooCoverage
from asistrader.market_data.fx.service import ServiceFx
from asistrader.market_data.fx.yahoo import YahooFx
from asistrader.market_data.instruments import INDEX, STOCK, InstrumentFacts
from asistrader.market_data.instruments.fake import FakeInstruments
from asistrader.market_data.instruments.service import ServiceInstruments
from asistrader.models.db import Benchmark
from asistrader.market_data.yahoo_sync import benchmarks as benchmark_sync
from asistrader.market_data.yahoo_sync import fx as fx_sync
from asistrader.market_data.yahoo_sync import tickers as ticker_sync
from tests.test_market_data.tickbase_stub import TickbaseStub

D1, D2, D3, D4, D5 = (date(2024, 1, d) for d in (2, 3, 4, 5, 8))


def bar(day: date, close: float) -> Bar:
    return Bar(day, close, close, close, close, close, 1000.0)


def bars(*days: date) -> list[Bar]:
    return [bar(day, 100.0 + i) for i, day in enumerate(days)]


class FakeHarness:
    counts_stored = True

    def __init__(self, db: Session, monkeypatch: pytest.MonkeyPatch, instruments: FakeInstruments) -> None:
        self._fake = FakeCoverage()
        self.adapter: Coverage = self._fake
        self.bars = self._fake.bars
        self.fx = self._fake.fx
        self.instruments = self._fake.instruments

    def list_instrument(self, symbol: str, listed: Sequence[Bar], currency: str = "USD") -> None:
        self._fake.list_instrument(symbol, listed, currency=currency)

    def list_index(self, symbol: str, listed: Sequence[Bar]) -> None:
        self._fake.list_instrument(symbol, listed, instrument_type=INDEX)

    def list_rate(self, currency: str, day: date, rate_to_usd: float) -> None:
        self._fake.list_rate(currency, day, rate_to_usd)

    def fail(self, symbol: str) -> None:
        self._fake.fail(symbol)

    def fail_currency(self, currency: str) -> None:
        self._fake.fail(currency)

    def throttle(self, symbol: str) -> None:
        self._fake.throttle(symbol)

    def throttle_currency(self, currency: str) -> None:
        self._fake.throttle(currency)


class YahooHarness:
    """The Yahoo adapter bound to a session, with yfinance replaced by an
    in-memory market. Instrument facts come from the tests' fake Instruments,
    as they come from the Instruments port in Yahoo mode too."""

    counts_stored = True

    def __init__(self, db: Session, monkeypatch: pytest.MonkeyPatch, instruments: FakeInstruments) -> None:
        self._db = db
        self._market: dict[str, list[Bar]] = {}
        self._failing: set[str] = set()
        self._throttling: set[str] = set()
        self.adapter: Coverage = YahooCoverage(db)
        self.bars = YahooBars(db)
        self.fx = YahooFx(db)
        self.instruments = instruments
        for module in (ticker_sync, benchmark_sync, fx_sync):
            monkeypatch.setattr(module, "fetch_from_yfinance", self._fetch)
        monkeypatch.setattr(
            ticker_sync, "fetch_splits_from_yfinance", lambda symbol: pd.Series([], dtype=float)
        )

    def _fetch(self, symbol: str, start: date, end: date) -> pd.DataFrame:
        if symbol in self._failing:
            raise ConnectionError(f"Yahoo is down for {symbol}")
        if symbol in self._throttling:
            raise YFRateLimitError()
        rows = [b for b in self._market.get(symbol, []) if start <= b.date <= end]
        if not rows:
            return pd.DataFrame()
        return pd.DataFrame(
            {
                "Open": [b.open for b in rows],
                "High": [b.high for b in rows],
                "Low": [b.low for b in rows],
                "Close": [b.close for b in rows],
                "Adj Close": [b.adj_close for b in rows],
                "Volume": [b.volume for b in rows],
            },
            index=pd.DatetimeIndex([b.date for b in rows]),
        )

    def list_instrument(self, symbol: str, listed: Sequence[Bar], currency: str = "USD") -> None:
        self.instruments.add(symbol, currency=currency)
        self._market[symbol] = list(listed)

    def list_index(self, symbol: str, listed: Sequence[Bar]) -> None:
        # AsisTrader knows an index as one of its benchmarks.
        self._db.add(Benchmark(symbol=symbol))
        self._db.commit()
        self.instruments.add(symbol, instrument_type=INDEX)
        self._market[symbol] = list(listed)

    def list_rate(self, currency: str, day: date, rate_to_usd: float) -> None:
        self._market.setdefault(f"{currency}USD=X", []).append(bar(day, rate_to_usd))

    def fail(self, symbol: str) -> None:
        self._failing.add(symbol)

    def fail_currency(self, currency: str) -> None:
        self._failing.add(f"{currency}USD=X")

    def throttle(self, symbol: str) -> None:
        self._throttling.add(symbol)

    def throttle_currency(self, currency: str) -> None:
        self._throttling.add(f"{currency}USD=X")


class ServiceHarness:
    """The service adapter tracking on a stubbed Tickbase whose market is
    in memory, read back through the Bars, FX and Instruments service
    adapters on the same Tickbase."""

    counts_stored = False

    def __init__(self, db: Session, monkeypatch: pytest.MonkeyPatch, instruments: FakeInstruments) -> None:
        self._tickbase = TickbaseStub()
        client = self._tickbase.client()
        self.adapter: Coverage = ServiceCoverage(client, db)
        self.bars = ServiceBars(client)
        self.fx = ServiceFx(client)
        self.instruments = ServiceInstruments(client)

    def list_instrument(self, symbol: str, listed: Sequence[Bar], currency: str = "USD") -> None:
        self._tickbase.list_instrument(InstrumentFacts(symbol, currency=currency, instrument_type=STOCK), listed)

    def list_index(self, symbol: str, listed: Sequence[Bar]) -> None:
        self._tickbase.list_instrument(InstrumentFacts(symbol, currency="USD", instrument_type=INDEX), listed)

    def list_rate(self, currency: str, day: date, rate_to_usd: float) -> None:
        self._tickbase.list_rate(currency, day, rate_to_usd)

    def fail(self, symbol: str) -> None:
        self._tickbase.fail_load(symbol)

    def fail_currency(self, currency: str) -> None:
        pytest.skip(
            "Tickbase loads FX rates in the background: a currency whose load fails "
            "shows as pending in FX reads, never in track"
        )

    def throttle(self, symbol: str) -> None:
        self._tickbase.rate_limit_track(symbol)

    def throttle_currency(self, currency: str) -> None:
        self._tickbase.rate_limit_track(currency)


ADAPTERS: dict[str, Callable[..., object]] = {
    "fake": FakeHarness,
    "yahoo": YahooHarness,
    "service": ServiceHarness,
}


@pytest.fixture(params=list(ADAPTERS))
def harness(
    request, db_session: Session, monkeypatch: pytest.MonkeyPatch, fake_instruments: FakeInstruments
) -> Iterator:
    yield ADAPTERS[request.param](db_session, monkeypatch, fake_instruments)


def stored_days(harness, symbol: str) -> list[date]:
    return [b.date for b in harness.bars.get_bars([symbol])[symbol]]


def tracked(harness, stored: int = 0) -> TrackStatus:
    """Tracked without an error, having stored `stored` bars or rates — when
    the adapter counts them."""
    return TrackStatus(stored=stored if harness.counts_stored else 0)


# ── Symbols ──


def test_tracking_an_unknown_symbol_makes_its_bars_and_facts_readable(harness) -> None:
    harness.list_instrument("AAA", bars(D1, D2, D3))

    report = harness.adapter.track(["AAA"], [], D1)

    assert report.symbols == {"AAA": tracked(harness, 3)}
    assert harness.bars.get_bars(["AAA"])["AAA"] == bars(D1, D2, D3)
    assert harness.instruments.get_facts("AAA").currency == "USD"


def test_history_is_tracked_from_since_onwards(harness) -> None:
    harness.list_instrument("AAA", bars(D1, D2, D3, D4, D5))

    harness.adapter.track(["AAA"], [], D3)

    assert stored_days(harness, "AAA") == [D3, D4, D5]


def test_tracking_with_an_earlier_since_extends_the_history_backwards(harness) -> None:
    harness.list_instrument("AAA", bars(D1, D2, D3, D4, D5))
    harness.adapter.track(["AAA"], [], D3)

    report = harness.adapter.track(["AAA"], [], D1)

    assert report.symbols["AAA"] == tracked(harness, 2)
    assert stored_days(harness, "AAA") == [D1, D2, D3, D4, D5]


def test_tracking_what_is_already_there_stores_nothing(harness) -> None:
    harness.list_instrument("AAA", bars(D1, D2, D3))
    harness.adapter.track(["AAA"], [], D1)

    report = harness.adapter.track(["AAA"], [], D1)

    assert report.symbols == {"AAA": tracked(harness, 0)}
    assert stored_days(harness, "AAA") == [D1, D2, D3]


def test_symbols_are_matched_case_insensitively_and_reported_upper_cased_in_order(harness) -> None:
    harness.list_instrument("BBB", bars(D1))
    harness.list_instrument("AAA", bars(D1))

    report = harness.adapter.track(["bbb", "AAA", "aaa"], [], D1)

    assert list(report.symbols) == ["BBB", "AAA"]
    assert stored_days(harness, "BBB") == [D1]


def test_an_index_instrument_is_tracked_like_any_symbol(harness) -> None:
    harness.list_index("^IDX", bars(D1, D2))

    report = harness.adapter.track(["^IDX"], [], D1)

    assert report.symbols == {"^IDX": tracked(harness, 2)}
    assert stored_days(harness, "^IDX") == [D1, D2]


def test_a_symbol_the_source_does_not_know_is_tracked_with_nothing_stored(harness) -> None:
    report = harness.adapter.track(["ZZZ"], [], D1)

    assert report.symbols == {"ZZZ": TrackStatus()}
    assert report.errors == {}
    assert stored_days(harness, "ZZZ") == []


def test_a_failing_symbol_is_reported_and_does_not_stop_the_others(harness) -> None:
    harness.list_instrument("AAA", bars(D1, D2))
    harness.list_instrument("BAD", bars(D1, D2))
    harness.fail("BAD")

    report = harness.adapter.track(["BAD", "AAA"], [], D1)

    assert not report.symbols["BAD"].ok
    assert set(report.errors) == {"BAD"}
    assert report.symbols["AAA"] == tracked(harness, 2)
    assert stored_days(harness, "AAA") == [D1, D2]
    assert not report.symbols["BAD"].throttled
    assert not report.throttled


def test_a_symbol_the_source_rate_limits_is_reported_throttled(harness) -> None:
    harness.list_instrument("AAA", bars(D1, D2))
    harness.throttle("AAA")

    report = harness.adapter.track(["AAA"], [], D1)

    assert report.symbols["AAA"].throttled
    assert not report.symbols["AAA"].ok
    assert set(report.errors) == {"AAA"}
    assert report.throttled


# ── Currencies ──


def test_tracking_a_currency_makes_its_rates_readable_from_since(harness) -> None:
    for day, rate in ((D1, 1.25), (D2, 1.26), (D3, 1.27)):
        harness.list_rate("GBP", day, rate)

    report = harness.adapter.track([], ["GBP"], D2)

    assert report.currencies == {"GBP": tracked(harness, 2)}
    history = harness.fx.rate_table(["GBP"], D1, D3).history("GBP")
    assert [(r.date, r.rate_to_usd) for r in history] == [(D2, 1.26), (D3, 1.27)]


def test_tracking_a_symbol_also_tracks_its_currency(harness) -> None:
    harness.list_instrument("SAP.DE", bars(D1, D2), currency="EUR")
    harness.list_rate("EUR", D1, 1.09)
    harness.list_rate("EUR", D2, 1.10)

    report = harness.adapter.track(["SAP.DE"], [], D1)

    assert report.currencies == {"EUR": tracked(harness, 2)}
    assert harness.fx.rate_table(["EUR"], D2, D2).rate_to_usd("EUR", D2) == 1.10


def test_requested_currencies_come_first_then_the_symbols_each_once(harness) -> None:
    harness.list_instrument("SAP.DE", bars(D1), currency="EUR")
    harness.list_instrument("AAA", bars(D1))

    report = harness.adapter.track(["SAP.DE", "AAA"], ["GBP", "EUR"], D1)

    assert list(report.currencies) == ["GBP", "EUR", "USD"]


def test_usd_is_the_anchor_and_never_needs_rates(harness) -> None:
    report = harness.adapter.track([], ["USD"], D1)

    assert report.currencies == {"USD": TrackStatus()}


def test_a_sub_unit_currency_is_tracked_through_its_parent(harness) -> None:
    harness.list_rate("GBP", D1, 1.25)

    report = harness.adapter.track([], ["GBp"], D1)

    assert report.currencies == {"GBp": tracked(harness, 1)}
    assert harness.fx.rate_table(["GBp"], D1, D1).rate_to_usd("GBp", D1) == pytest.approx(0.0125)


def test_a_failing_currency_is_reported_and_does_not_stop_the_others(harness) -> None:
    harness.list_rate("GBP", D1, 1.25)
    harness.list_rate("EUR", D1, 1.09)
    harness.fail_currency("EUR")

    report = harness.adapter.track([], ["EUR", "GBP"], D1)

    assert set(report.errors) == {"EUR"}
    assert report.currencies["GBP"] == tracked(harness, 1)


def test_a_currency_the_source_rate_limits_is_reported_throttled(harness) -> None:
    harness.list_rate("EUR", D1, 1.09)
    harness.throttle_currency("EUR")

    report = harness.adapter.track([], ["EUR"], D1)

    assert report.currencies["EUR"].throttled
    assert set(report.errors) == {"EUR"}
    assert report.throttled
