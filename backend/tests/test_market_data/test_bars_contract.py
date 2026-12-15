"""The Bars contract: what every Bars adapter must do (ADR 0005).

Each adapter is driven through a harness that knows how to make its source
hold an instrument's bars (`given_bars`) or an index Instrument's
(`given_index_bars`). The assertions only use the port, so they hold for
every adapter alike. The Yahoo adapter reads the test database's tables; the
service adapter a stubbed Tickbase (`tickbase_stub`).

To add an adapter, add a harness and list it in `ADAPTERS`.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from datetime import date

import pytest
from sqlalchemy.orm import Session

from asistrader.market_data.bars import Bar, Bars, CloseSeries, DateBounds
from asistrader.market_data.bars.fake import FakeBars
from asistrader.market_data.bars.service import ServiceBars
from asistrader.market_data.bars.yahoo import YahooBars
from asistrader.models.db import Benchmark, BenchmarkMarketData, MarketData, Ticker
from tests.test_market_data.tickbase_stub import TickbaseStub

D1, D2, D3, D4, D5 = (date(2024, 1, d) for d in (2, 3, 4, 5, 8))


def bar(day: date, close: float | None, adj_close: float | None = None) -> Bar:
    """A bar whose OHLC are all `close`, as the contract needs no more."""
    return Bar(day, close, close, close, close, adj_close, 1000.0)


class FakeHarness:
    def __init__(self) -> None:
        self._fake = FakeBars()
        self.adapter: Bars = self._fake

    def given_bars(self, symbol: str, bars: Sequence[Bar]) -> None:
        self._fake.add_bars(symbol, bars)

    def given_index_bars(self, symbol: str, bars: Sequence[Bar]) -> None:
        # An index has no splits or dividends: its adjusted close is its close.
        self._fake.add_bars(symbol, [Bar(b.date, b.open, b.high, b.low, b.close, b.close, b.volume) for b in bars])


class YahooHarness:
    """The Yahoo adapter bound to a session: instruments' bars in
    `market_data`, benchmarks' in `benchmark_market_data`."""

    def __init__(self, db: Session) -> None:
        self._db = db
        self.adapter: Bars = YahooBars(db)

    def given_bars(self, symbol: str, bars: Sequence[Bar]) -> None:
        self._db.add(Ticker(symbol=symbol))
        self._db.add_all(
            MarketData(
                ticker=symbol, date=b.date, open=b.open, high=b.high, low=b.low,
                close=b.close, adj_close=b.adj_close, volume=b.volume,
            )
            for b in bars
        )
        self._db.commit()

    def given_index_bars(self, symbol: str, bars: Sequence[Bar]) -> None:
        self._db.add(Benchmark(symbol=symbol))
        self._db.add_all(
            BenchmarkMarketData(
                benchmark=symbol, date=b.date, open=b.open, high=b.high, low=b.low,
                close=b.close, volume=b.volume,
            )
            for b in bars
        )
        self._db.commit()


class ServiceHarness:
    """The service adapter against a stubbed Tickbase holding the bars, as
    Tickbase stores Yahoo's: an index's Adj Close is its Close."""

    def __init__(self) -> None:
        self._tickbase = TickbaseStub()
        self.adapter: Bars = ServiceBars(self._tickbase.client())

    def given_bars(self, symbol: str, bars: Sequence[Bar]) -> None:
        self._tickbase.given_bars(symbol, bars)

    def given_index_bars(self, symbol: str, bars: Sequence[Bar]) -> None:
        self._tickbase.given_bars(
            symbol, [Bar(b.date, b.open, b.high, b.low, b.close, b.close, b.volume) for b in bars]
        )


ADAPTERS: dict[str, Callable[[Session], object]] = {
    "fake": lambda db: FakeHarness(),
    "yahoo": YahooHarness,
    "service": lambda db: ServiceHarness(),
}


@pytest.fixture(params=list(ADAPTERS))
def harness(request, db_session: Session) -> Iterator:
    yield ADAPTERS[request.param](db_session)


# ── get_closes ──


def test_closes_carry_raw_and_adjusted_closes_in_date_order(harness) -> None:
    harness.given_bars("AAA", [bar(D2, 11.0, 10.5), bar(D1, 10.0, 9.5)])

    series = harness.adapter.get_closes(["AAA"])["AAA"]

    assert series == CloseSeries(dates=(D1, D2), close=(10.0, 11.0), adj_close=(9.5, 10.5))
    assert series.raw() == [(D1, 10.0), (D2, 11.0)]
    assert series.adjusted() == [(D1, 9.5), (D2, 10.5)]


def test_an_unfilled_adjusted_close_is_none_and_left_out_of_the_adjusted_series(harness) -> None:
    harness.given_bars("AAA", [bar(D1, 10.0, 9.5), bar(D2, 11.0, None)])

    series = harness.adapter.get_closes(["AAA"])["AAA"]

    assert series.adj_close == (9.5, None)
    assert series.raw() == [(D1, 10.0), (D2, 11.0)]
    assert series.adjusted() == [(D1, 9.5)]


def test_a_day_without_a_raw_close_is_left_out(harness) -> None:
    harness.given_bars("AAA", [bar(D1, 10.0, 9.5), bar(D2, None), bar(D3, 12.0, 11.5)])

    assert harness.adapter.get_closes(["AAA"])["AAA"].dates == (D1, D3)


def test_closes_range_is_inclusive_at_both_ends(harness) -> None:
    harness.given_bars("AAA", [bar(d, float(i), float(i)) for i, d in enumerate([D1, D2, D3, D4, D5])])

    assert harness.adapter.get_closes(["AAA"], start=D2, end=D4)["AAA"].dates == (D2, D3, D4)
    assert harness.adapter.get_closes(["AAA"], start=D4)["AAA"].dates == (D4, D5)
    assert harness.adapter.get_closes(["AAA"], end=D2)["AAA"].dates == (D1, D2)
    assert harness.adapter.get_closes(["AAA"], start=D3, end=D3)["AAA"].dates == (D3,)


def test_one_call_answers_every_symbol_with_its_own_closes(harness) -> None:
    harness.given_bars("AAA", [bar(D1, 10.0, 10.0), bar(D2, 11.0, 11.0)])
    harness.given_bars("BBB", [bar(D2, 20.0, 19.0)])
    harness.given_index_bars("^IDX", [bar(D1, 4000.0)])

    closes = harness.adapter.get_closes(["AAA", "BBB", "^IDX", "ZZZ"])

    assert closes == {
        "AAA": CloseSeries((D1, D2), (10.0, 11.0), (10.0, 11.0)),
        "BBB": CloseSeries((D2,), (20.0,), (19.0,)),
        "^IDX": CloseSeries((D1,), (4000.0,), (4000.0,)),
        "ZZZ": CloseSeries(),
    }


def test_a_symbol_with_no_data_is_an_empty_series(harness) -> None:
    assert harness.adapter.get_closes(["ZZZ"]) == {"ZZZ": CloseSeries()}


def test_closes_match_symbols_case_insensitively_and_key_them_upper_cased(harness) -> None:
    harness.given_bars("AAA", [bar(D1, 10.0, 10.0)])

    closes = harness.adapter.get_closes(["aaa", "zzz"])

    assert set(closes) == {"AAA", "ZZZ"}
    assert closes["AAA"].close == (10.0,)


def test_no_symbols_is_an_empty_answer(harness) -> None:
    assert harness.adapter.get_closes([]) == {}
    assert harness.adapter.get_bars([]) == {}
    assert harness.adapter.get_bounds([]) == {}


# ── index Instruments ──


def test_an_index_adjusted_close_is_its_close(harness) -> None:
    harness.given_index_bars("^IDX", [bar(D1, 4000.0), bar(D2, 4010.0)])

    series = harness.adapter.get_closes(["^IDX"])["^IDX"]

    assert series.adjusted() == series.raw() == [(D1, 4000.0), (D2, 4010.0)]


def test_an_index_has_bars_and_bounds_like_any_symbol(harness) -> None:
    harness.given_index_bars("^IDX", [bar(D1, 4000.0), bar(D2, 4010.0), bar(D3, 4020.0)])

    bars = harness.adapter.get_bars(["^IDX"], start=D2)["^IDX"]

    assert [b.date for b in bars] == [D2, D3]
    assert bars[0] == Bar(D2, 4010.0, 4010.0, 4010.0, 4010.0, 4010.0, 1000.0)
    assert harness.adapter.get_bounds(["^IDX"]) == {"^IDX": DateBounds(D1, D3)}


# ── get_bars ──


def test_bars_carry_every_field_in_date_order(harness) -> None:
    harness.given_bars(
        "AAA",
        [
            Bar(D2, 11.0, 12.0, 10.5, 11.5, 11.2, 2000.0),
            Bar(D1, 10.0, 11.0, 9.0, 10.5, 10.1, 1500.0),
        ],
    )

    assert harness.adapter.get_bars(["AAA"]) == {
        "AAA": [
            Bar(D1, 10.0, 11.0, 9.0, 10.5, 10.1, 1500.0),
            Bar(D2, 11.0, 12.0, 10.5, 11.5, 11.2, 2000.0),
        ]
    }


def test_bars_keep_days_with_missing_values(harness) -> None:
    harness.given_bars("AAA", [bar(D1, 10.0), Bar(D2, None, None, None, None, None, None)])

    bars = harness.adapter.get_bars(["AAA"])["AAA"]

    assert bars[1] == Bar(D2, None, None, None, None, None, None)


def test_bars_range_is_inclusive_at_both_ends(harness) -> None:
    harness.given_bars("AAA", [bar(d, 1.0) for d in (D1, D2, D3, D4, D5)])

    bars = harness.adapter.get_bars(["aaa"], start=D2, end=D4)

    assert [b.date for b in bars["AAA"]] == [D2, D3, D4]


def test_bars_of_many_symbols_in_one_call(harness) -> None:
    harness.given_bars("AAA", [bar(D1, 1.0)])
    harness.given_bars("BBB", [bar(D1, 2.0), bar(D2, 3.0)])

    bars = harness.adapter.get_bars(["AAA", "BBB", "ZZZ"])

    assert {s: [b.close for b in rows] for s, rows in bars.items()} == {
        "AAA": [1.0],
        "BBB": [2.0, 3.0],
        "ZZZ": [],
    }


# ── get_bars_before ──


def test_the_bar_before_is_the_last_one_strictly_before_the_day(harness) -> None:
    harness.given_bars("AAA", [bar(D1, 1.0), bar(D3, 3.0), bar(D4, 4.0)])

    # D2 has no bar: the one before it is D1's, however far back; D4's own
    # bar never counts as before D4.
    assert harness.adapter.get_bars_before(["AAA"], D4) == {"AAA": bar(D3, 3.0)}
    assert harness.adapter.get_bars_before(["AAA"], D3) == {"AAA": bar(D1, 1.0)}
    assert harness.adapter.get_bars_before(["AAA"], D5) == {"AAA": bar(D4, 4.0)}


def test_there_is_no_bar_before_the_first_one(harness) -> None:
    harness.given_bars("AAA", [bar(D2, 2.0)])

    assert harness.adapter.get_bars_before(["AAA", "ZZZ"], D2) == {"AAA": None, "ZZZ": None}


def test_the_bar_before_carries_every_field_even_missing_ones(harness) -> None:
    harness.given_bars(
        "AAA",
        [Bar(D1, 10.0, 11.0, 9.0, 10.5, 10.1, 1500.0), Bar(D2, None, None, None, None, None, None)],
    )

    assert harness.adapter.get_bars_before(["AAA"], D3) == {"AAA": Bar(D2, None, None, None, None, None, None)}
    assert harness.adapter.get_bars_before(["AAA"], D2) == {"AAA": Bar(D1, 10.0, 11.0, 9.0, 10.5, 10.1, 1500.0)}


def test_the_bars_before_of_many_symbols_in_one_call(harness) -> None:
    harness.given_bars("AAA", [bar(D1, 1.0), bar(D2, 2.0)])
    harness.given_bars("BBB", [bar(D3, 3.0)])
    harness.given_index_bars("^IDX", [bar(D1, 4000.0), bar(D4, 4030.0)])

    assert harness.adapter.get_bars_before(["aaa", "BBB", "^IDX"], D4) == {
        "AAA": bar(D2, 2.0),
        "BBB": bar(D3, 3.0),
        "^IDX": Bar(D1, 4000.0, 4000.0, 4000.0, 4000.0, 4000.0, 1000.0),
    }
    assert harness.adapter.get_bars_before([], D4) == {}


# ── get_bounds ──


def test_bounds_are_the_first_and_last_stored_day(harness) -> None:
    harness.given_bars("AAA", [bar(D3, 1.0), bar(D1, 1.0), bar(D2, None)])
    harness.given_bars("BBB", [bar(D5, 1.0)])

    assert harness.adapter.get_bounds(["AAA", "bbb", "ZZZ"]) == {
        "AAA": DateBounds(D1, D3),
        "BBB": DateBounds(D5, D5),
        "ZZZ": DateBounds(None, None),
    }
