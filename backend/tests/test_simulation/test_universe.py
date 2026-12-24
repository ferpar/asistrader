"""The eligible universe of a Simulation Date: instruments with at least
`MIN_CLOSES` daily closes in the `WINDOW_DAYS` calendar days ending on it,
read through the Bars port."""

from datetime import date, timedelta

import pytest

from asistrader.market_data.bars import Bar
from asistrader.market_data.bars.fake import FakeBars
from asistrader.simulation.engine.universe import (
    MIN_CLOSES,
    WINDOW_DAYS,
    Eligibility,
    eligible_universe,
)


def bar(day: date, close: float | None = 10.0) -> Bar:
    return Bar(day, close, close, close, close, close, 1.0)


def daily(first: date, n: int) -> list[Bar]:
    """`n` closes on consecutive calendar days from `first`."""
    return [bar(first + timedelta(days=i)) for i in range(n)]


def day(n: int, first: date = date(2015, 1, 1)) -> date:
    return first + timedelta(days=n)


START = date(2015, 1, 1)
NEW_START = date(2020, 1, 1)


@pytest.fixture
def bars() -> FakeBars:
    fake = FakeBars()
    fake.add_bars("OLD", daily(START, 4000))  # its 253rd close on day 252
    fake.add_bars("NEW", daily(NEW_START, 500))  # its 253rd close on 2020-09-09
    fake.add_bars("SHORT", daily(START, MIN_CLOSES - 1))
    return fake


def test_the_window_is_the_radars_400_days_and_the_1y_momentums_253_closes() -> None:
    assert (WINDOW_DAYS, MIN_CLOSES) == (400, 253)


def test_eligible_on_a_day_with_enough_closes_in_its_window_its_own_included(bars: FakeBars) -> None:
    symbols = ["OLD", "NEW", "SHORT"]

    assert eligible_universe(bars, symbols, day(MIN_CLOSES - 2)) == ()
    # The 253rd close is the day's own.
    assert eligible_universe(bars, symbols, day(MIN_CLOSES - 1)) == ("OLD",)
    assert eligible_universe(bars, ["old", "new", "short", "NONE"], date(2020, 12, 1)) == ("OLD", "NEW")


def test_a_later_listing_drops_out_until_it_has_enough(bars: FakeBars) -> None:
    assert eligible_universe(bars, ["NEW"], day(MIN_CLOSES - 2, NEW_START)) == ()
    assert eligible_universe(bars, ["NEW"], day(MIN_CLOSES - 1, NEW_START)) == ("NEW",)


def test_closes_older_than_the_window_do_not_count(bars: FakeBars) -> None:
    """NEW's closes stop on day 499; it stays eligible while 253 of them are
    still in the window."""
    last_eligible = day(500 - MIN_CLOSES, NEW_START) + timedelta(days=WINDOW_DAYS)

    assert eligible_universe(bars, ["NEW"], last_eligible) == ("NEW",)
    assert eligible_universe(bars, ["NEW"], last_eligible + timedelta(days=1)) == ()


def test_days_without_a_close_do_not_count() -> None:
    fake = FakeBars()
    fake.add_bars("GAPPY", [*daily(START, MIN_CLOSES - 1), bar(day(MIN_CLOSES - 1), None), bar(day(MIN_CLOSES))])

    assert eligible_universe(fake, ["GAPPY"], day(MIN_CLOSES - 1)) == ()
    assert eligible_universe(fake, ["GAPPY"], day(MIN_CLOSES)) == ("GAPPY",)


def test_the_universe_reads_nothing_after_the_day(bars: FakeBars) -> None:
    calls: list[tuple[date | None, date | None]] = []
    original = bars.get_closes

    def spy(symbols, start=None, end=None):  # type: ignore[no-untyped-def]
        calls.append((start, end))
        return original(symbols, start, end)

    bars.get_closes = spy  # type: ignore[method-assign]
    eligible_universe(bars, ["OLD"], date(2018, 6, 1))

    assert calls == [(date(2018, 6, 1) - timedelta(days=WINDOW_DAYS), date(2018, 6, 1))]


def test_eligibility_says_from_when_each_symbol_is_eligible(bars: FakeBars) -> None:
    eligibility = Eligibility.read(bars, ["OLD", "NEW", "SHORT", "NONE"])

    assert eligibility.symbols == ("OLD", "NEW", "SHORT", "NONE")
    assert [eligibility.first_day(s) for s in eligibility.symbols] == [
        day(MIN_CLOSES - 1),
        day(MIN_CLOSES - 1, NEW_START),
        None,
        None,
    ]


def test_eligibility_on_a_day_matches_the_universe_of_that_day(bars: FakeBars) -> None:
    symbols = ["OLD", "NEW", "SHORT", "NONE"]
    eligibility = Eligibility.read(bars, symbols)
    new_ends = day(500 - MIN_CLOSES, NEW_START) + timedelta(days=WINDOW_DAYS)

    for d in (
        date(2015, 6, 1),
        day(MIN_CLOSES - 1),
        day(MIN_CLOSES - 1, NEW_START),
        new_ends,
        new_ends + timedelta(days=1),
        date(2026, 1, 1),
    ):
        assert eligibility.on(d) == eligible_universe(bars, symbols, d)
        assert eligibility.count_on(d) == len(eligible_universe(bars, symbols, d))


def test_a_gap_longer_than_the_window_makes_two_spans() -> None:
    fake = FakeBars()
    fake.add_bars("BACK", [*daily(START, 300), *daily(date(2019, 1, 1), 300)])

    spans = Eligibility.read(fake, ["BACK"]).spans["BACK"]

    assert [a for a, _ in spans] == [day(MIN_CLOSES - 1), day(MIN_CLOSES - 1, date(2019, 1, 1))]


def test_the_earliest_day_with_enough_of_the_universe(bars: FakeBars) -> None:
    eligibility = Eligibility.read(bars, ["OLD", "NEW", "SHORT", "NONE"])

    with pytest.raises(ValueError):
        eligibility.earliest_with(0)
    assert eligibility.earliest_with(1) == day(MIN_CLOSES - 1)
    assert eligibility.earliest_with(2) == day(MIN_CLOSES - 1, NEW_START)
    assert eligibility.earliest_with(3) is None


def test_the_earliest_day_counts_symbols_eligible_at_the_same_time() -> None:
    """A Symbol whose closes stopped before another's started never makes
    two at once."""
    fake = FakeBars()
    fake.add_bars("GONE", daily(START, 300))
    fake.add_bars("LATE", daily(date(2020, 1, 1), 300))

    assert Eligibility.read(fake, ["GONE", "LATE"]).earliest_with(2) is None


def test_the_earliest_day_for_a_share_of_the_universe(bars: FakeBars) -> None:
    eligibility = Eligibility.read(bars, ["OLD", "NEW", "SHORT", "NONE"])

    assert eligibility.count_for_share(0.5) == 2
    assert eligibility.earliest_with_share(0.25) == day(MIN_CLOSES - 1)
    assert eligibility.earliest_with_share(0.5) == day(MIN_CLOSES - 1, NEW_START)
    assert eligibility.earliest_with_share(0.51) is None


def test_a_different_minimum_and_window(bars: FakeBars) -> None:
    assert eligible_universe(bars, ["SHORT"], date(2015, 12, 1), min_closes=MIN_CLOSES - 1) == ("SHORT",)
    assert eligible_universe(bars, ["OLD"], day(99), min_closes=100, window_days=99) == ("OLD",)
    assert eligible_universe(bars, ["OLD"], day(99), min_closes=100, window_days=98) == ()
