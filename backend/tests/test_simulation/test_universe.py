"""The eligible universe of a Simulation Date: instruments with at least
`MIN_BARS` daily bars before it, read through the Bars port."""

from datetime import date, timedelta

import pytest

from asistrader.market_data.bars import Bar
from asistrader.market_data.bars.fake import FakeBars
from asistrader.simulation.engine.universe import MIN_BARS, Eligibility, eligible_universe


def bar(day: date, close: float | None = 10.0) -> Bar:
    return Bar(day, close, close, close, close, close, 1.0)


def daily(first: date, n: int) -> list[Bar]:
    return [bar(first + timedelta(days=i)) for i in range(n)]


START = date(2015, 1, 1)


@pytest.fixture
def bars() -> FakeBars:
    fake = FakeBars()
    fake.add_bars("OLD", daily(START, 2000))  # 400th bar on 2016-02-04
    fake.add_bars("NEW", daily(date(2020, 1, 1), 500))  # 400th bar on 2021-02-03
    fake.add_bars("SHORT", daily(START, 399))
    return fake


def test_the_universe_needs_400_bars_before_the_day() -> None:
    assert MIN_BARS == 400


def test_eligible_on_a_day_are_the_symbols_with_enough_bars_strictly_before_it(bars: FakeBars) -> None:
    fourth_hundredth = START + timedelta(days=MIN_BARS - 1)

    assert eligible_universe(bars, ["OLD", "NEW", "SHORT"], fourth_hundredth) == ()
    assert eligible_universe(bars, ["OLD", "NEW", "SHORT"], fourth_hundredth + timedelta(days=1)) == ("OLD",)
    assert eligible_universe(bars, ["old", "new", "short", "NONE"], date(2026, 1, 1)) == ("OLD", "NEW")


def test_a_later_listing_drops_out_until_it_has_enough(bars: FakeBars) -> None:
    assert eligible_universe(bars, ["NEW"], date(2021, 2, 3)) == ()
    assert eligible_universe(bars, ["NEW"], date(2021, 2, 4)) == ("NEW",)


def test_days_without_a_close_do_not_count() -> None:
    fake = FakeBars()
    fake.add_bars("GAPPY", [*daily(START, MIN_BARS - 1), bar(START + timedelta(days=MIN_BARS - 1), None)])
    fake.add_bars("GAPPY", [bar(START + timedelta(days=MIN_BARS))])

    assert eligible_universe(fake, ["GAPPY"], START + timedelta(days=MIN_BARS)) == ()
    assert eligible_universe(fake, ["GAPPY"], START + timedelta(days=MIN_BARS + 1)) == ("GAPPY",)


def test_the_universe_reads_no_bar_on_or_after_the_day(bars: FakeBars) -> None:
    calls: list[tuple[date | None, date | None]] = []
    original = bars.get_closes

    def spy(symbols, start=None, end=None):  # type: ignore[no-untyped-def]
        calls.append((start, end))
        return original(symbols, start, end)

    bars.get_closes = spy  # type: ignore[method-assign]
    eligible_universe(bars, ["OLD"], date(2018, 6, 1))

    assert calls and all(end is not None and end < date(2018, 6, 1) for _, end in calls)


def test_eligibility_says_from_when_each_symbol_is_eligible(bars: FakeBars) -> None:
    eligibility = Eligibility.read(bars, ["OLD", "NEW", "SHORT", "NONE"])

    assert eligibility.symbols == ("OLD", "NEW", "SHORT", "NONE")
    assert eligibility.eligible_from == {
        "OLD": START + timedelta(days=MIN_BARS),
        "NEW": date(2021, 2, 4),
        "SHORT": None,
        "NONE": None,
    }


def test_eligibility_on_a_day_matches_the_universe_of_that_day(bars: FakeBars) -> None:
    symbols = ["OLD", "NEW", "SHORT", "NONE"]
    eligibility = Eligibility.read(bars, symbols)

    for day in (date(2016, 1, 1), date(2016, 2, 5), date(2021, 2, 3), date(2021, 2, 4), date(2026, 1, 1)):
        assert eligibility.on(day) == eligible_universe(bars, symbols, day)
        assert eligibility.count_on(day) == len(eligible_universe(bars, symbols, day))


def test_the_earliest_day_with_enough_of_the_universe(bars: FakeBars) -> None:
    eligibility = Eligibility.read(bars, ["OLD", "NEW", "SHORT", "NONE"])

    with pytest.raises(ValueError):
        eligibility.earliest_with(0)
    assert eligibility.earliest_with(1) == START + timedelta(days=MIN_BARS)
    assert eligibility.earliest_with(2) == date(2021, 2, 4)
    assert eligibility.earliest_with(3) is None


def test_the_earliest_day_for_a_share_of_the_universe(bars: FakeBars) -> None:
    eligibility = Eligibility.read(bars, ["OLD", "NEW", "SHORT", "NONE"])

    assert eligibility.earliest_with_share(0.25) == START + timedelta(days=MIN_BARS)
    assert eligibility.earliest_with_share(0.5) == date(2021, 2, 4)
    assert eligibility.earliest_with_share(0.51) is None


def test_a_different_minimum(bars: FakeBars) -> None:
    assert eligible_universe(bars, ["SHORT"], date(2026, 1, 1), min_bars=399) == ("SHORT",)
    assert Eligibility.read(bars, ["SHORT"], min_bars=399).eligible_from["SHORT"] == START + timedelta(days=399)
