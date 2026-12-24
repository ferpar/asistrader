"""A Simulation's Radar on a day (ADR 0011): the eligible universe's cards
and the Benchmarks', in one currency, as traded that day."""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from asistrader.market_data.bars import Bar, CloseSeries
from asistrader.market_data.fx import FxRate, FxRateTable
from asistrader.market_data.bars.fake import FakeBars
from asistrader.market_data.fx.fake import FakeFx
from asistrader.market_data.splits import Split
from asistrader.market_data.splits.fake import FakeSplits
from asistrader.simulation.engine.cards import radar_card
from asistrader.simulation.engine.radar import as_traded, in_currency, simulation_radar


def weekdays(start: date, end: date) -> list[date]:
    out, day = [], start
    while day <= end:
        if day.weekday() < 5:
            out.append(day)
        day += timedelta(days=1)
    return out


DAYS = weekdays(date(2018, 1, 1), date(2020, 6, 30))
DAY = date(2019, 6, 3)


def bars_of(values: dict[date, float]) -> list[Bar]:
    return [Bar(d, v, v, v, v, v * 0.95, 1.0) for d, v in values.items()]


def series(start: float, step: float, days: list[date] = DAYS) -> dict[date, float]:
    return {d: start + step * i + (2 if i % 5 < 2 else -2) for i, d in enumerate(days)}


@pytest.fixture
def market() -> tuple[FakeBars, FakeFx, FakeSplits]:
    bars, fx, splits = FakeBars(), FakeFx(), FakeSplits()
    bars.add_bars("ACME", bars_of(series(100, 0.1)))
    bars.add_bars("EURO", bars_of(series(50, 0.05)))
    # Listed too late to be eligible on DAY.
    bars.add_bars("NEWCO", bars_of(series(10, 0.01, [d for d in DAYS if d >= date(2019, 1, 1)])))
    bars.add_bars("^IDX", bars_of(series(3000, 1)))
    for i, d in enumerate(DAYS):
        fx.set_rate("EUR", d, 1.1 + 0.001 * i)
    return bars, fx, splits


def test_the_radar_holds_the_eligible_universe_and_the_benchmarks(market) -> None:
    bars, fx, splits = market

    radar = simulation_radar(
        bars, fx, splits, {"ACME": "USD", "EURO": "EUR", "NEWCO": "USD"}, {"^IDX": "USD"}, DAY, "USD"
    )

    assert set(radar.instruments) == {"ACME", "EURO"}
    assert set(radar.benchmarks) == {"^IDX"}
    assert radar.benchmarks["^IDX"].card.momentum is None
    assert radar.instruments["ACME"].card.momentum is not None
    assert radar.instruments["ACME"].card.last_close.date == DAY


def test_series_are_converted_to_the_radar_s_currency_day_by_day(market) -> None:
    bars, fx, splits = market

    radar = simulation_radar(bars, fx, splits, {"EURO": "EUR"}, {}, DAY, "USD")

    entry = radar.instruments["EURO"]
    i = DAYS.index(DAY)
    raw = series(50, 0.05)[DAY]
    assert entry.card.last_close.close == pytest.approx(raw * (1.1 + 0.001 * i))
    window = [d for d in DAYS if DAY - timedelta(days=400) <= d <= DAY]
    j = DAYS.index(window[0])
    assert entry.first_close == pytest.approx(series(50, 0.05)[window[0]] * (1.1 + 0.001 * j))
    assert entry.dates == tuple(window)
    assert len(entry.dates) == len(entry.card.rsi.series)


def test_later_splits_are_undone_so_levels_are_what_traded_that_day(market) -> None:
    bars, fx, splits = market
    # Stored closes are restated to the latest basis: a 2-for-1 after DAY
    # halved every close before it.
    splits.add_split("ACME", date(2020, 1, 15), 2)
    splits.add_split("ACME", date(2019, 1, 15), 3)  # before DAY: already the day's basis

    radar = simulation_radar(bars, fx, splits, {"ACME": "USD"}, {}, DAY, "USD")

    assert radar.instruments["ACME"].card.last_close.close == pytest.approx(series(100, 0.1)[DAY] * 2)


def test_nothing_after_the_day_changes_the_radar(market) -> None:
    bars, fx, splits = market
    before = simulation_radar(bars, fx, splits, {"ACME": "USD", "EURO": "EUR"}, {"^IDX": "USD"}, DAY, "EUR")

    later = [d for d in DAYS if d > DAY]
    bars.add_bars("ACME", bars_of({d: 9999.0 for d in later}))
    bars.add_bars("^IDX", bars_of({d: 1.0 for d in later}))
    for d in later:
        fx.set_rate("EUR", d, 99.0)

    after = simulation_radar(bars, fx, splits, {"ACME": "USD", "EURO": "EUR"}, {"^IDX": "USD"}, DAY, "EUR")
    assert after == before


def test_in_currency_carries_the_last_rate_and_drops_days_before_any() -> None:
    d1, d2, d3 = date(2020, 1, 1), date(2020, 1, 2), date(2020, 1, 3)
    table = FxRateTable.select(d1, d3, {"EUR": [FxRate("EUR", d2, 2.0)]})
    s = CloseSeries((d1, d2, d3), (10.0, 11.0, 12.0), (9.0, None, 11.0))

    out = in_currency(s, "EUR", "USD", table)

    assert out == CloseSeries((d2, d3), (22.0, 24.0), (None, 22.0))
    assert in_currency(s, "USD", "USD", table) is s


def test_as_traded_multiplies_by_the_splits_after_the_day() -> None:
    d1, d2 = date(2020, 1, 1), date(2020, 1, 2)
    s = CloseSeries((d1, d2), (10.0, 11.0), (9.0, 10.0))
    splits = (Split(d2, Decimal("4")), Split(date(2020, 3, 1), Decimal("2")), Split(date(2021, 1, 1), Decimal("0.5")))

    assert as_traded(s, splits, d2) == CloseSeries((d1, d2), (10.0, 11.0), (9.0, 10.0))
    assert as_traded(s, splits[:2], d2) == CloseSeries((d1, d2), (20.0, 22.0), (18.0, 20.0))


def test_a_symbol_without_closes_gets_the_card_s_error(market) -> None:
    bars, fx, splits = market
    radar = simulation_radar(bars, fx, splits, {}, {"^NONE": "USD"}, DAY, "USD")
    assert radar.benchmarks["^NONE"].card == radar_card("^NONE", CloseSeries(), DAY, benchmark=True)
    assert radar.benchmarks["^NONE"].first_close is None
