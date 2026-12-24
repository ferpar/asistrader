"""A Simulation's Radar on a day (ADR 0011).

The cards of the day's eligible universe and of the Benchmarks, every series
expressed in one currency (what a Player earns in) and as traded that day:

  * **In the Radar's currency.** Each close is converted at the day's rate
    (carried from the last one before it, `FxRateTable.carried_factor`); a
    day before any rate of its currency is dropped. Adjusted closes too, so
    the Momentum Score is the return in that currency.
  * **As traded.** Stored closes are restated to the latest Split's basis
    (ADR 0002), which on a day before a later Split shows post-split levels
    and hints at it. `as_traded` undoes the Splits after the day, so levels
    are the day's and stay so whatever Splits come later.

Nothing after the day is read: bars, rates and the card window all end on it
(a Split's date and ratio are read, never its prices).

Each card comes with its window's first close (`first_close`, in the same
currency and basis), which a Blind Simulation rebases its prices to, its
window's sessions (`dates`) and its closes on them (`closes`).
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date

from asistrader.market_data.bars import Bars, CloseSeries
from asistrader.market_data.fx import Fx, FxRateTable, FxRateUnavailable
from asistrader.market_data.splits import Split, Splits
from asistrader.simulation.engine.cards import RadarCard, radar_card, window_start
from asistrader.simulation.engine.universe import eligible_universe


@dataclass(frozen=True)
class SimulationCard:
    """A card, its window's first close (None without closes), the window's
    sessions (`dates`, aligned with `card.rsi.series`), which a Blind
    Simulation realigns its series on, and its closes on them (`closes`, in
    the Radar's currency and as traded on its day), which a Player reads
    rebased (`simulation.closes`)."""

    card: RadarCard
    first_close: float | None
    dates: tuple[date, ...] = ()
    closes: tuple[float, ...] = ()


@dataclass(frozen=True)
class SimulationRadar:
    """The Radar of `day` in `currency`, keyed by upper-cased Symbol."""

    day: date
    currency: str
    instruments: Mapping[str, SimulationCard]
    benchmarks: Mapping[str, SimulationCard]


def in_currency(series: CloseSeries, from_ccy: str, to_ccy: str, table: FxRateTable) -> CloseSeries:
    """`series` (in `from_ccy`) in `to_ccy`, each day at that day's carried
    rate. Days before any rate are dropped. `table` must cover the series."""
    if from_ccy == to_ccy:
        return series
    dates: list[date] = []
    close: list[float] = []
    adj: list[float | None] = []
    for d, c, a in zip(series.dates, series.close, series.adj_close):
        try:
            factor = table.carried_factor(from_ccy, to_ccy, d)
        except FxRateUnavailable:
            continue
        dates.append(d)
        close.append(c * factor)
        adj.append(None if a is None else a * factor)
    return CloseSeries(tuple(dates), tuple(close), tuple(adj))


def as_traded(series: CloseSeries, splits: Iterable[Split], day: date) -> CloseSeries:
    """`series` (closes up to `day`, in the latest Split's basis) in `day`'s
    basis: multiplied by the ratio of every Split effective after `day`."""
    factor = 1.0
    for split in splits:
        if split.date > day:
            factor *= float(split.ratio)
    if factor == 1.0:
        return series
    return CloseSeries(
        series.dates,
        tuple(c * factor for c in series.close),
        tuple(None if a is None else a * factor for a in series.adj_close),
    )


def day_series(
    series: CloseSeries, splits: Iterable[Split], from_ccy: str, currency: str, table: FxRateTable, day: date
) -> CloseSeries:
    """A Symbol's stored closes (in `from_ccy`, up to `day`) as a Simulation
    on `day` sees them: as traded that day, in `currency`."""
    return in_currency(as_traded(series, splits, day), from_ccy, currency, table)


def simulation_radar(
    bars: Bars,
    fx: Fx,
    splits: Splits,
    instruments: Mapping[str, str],
    benchmarks: Mapping[str, str],
    day: date,
    currency: str,
) -> SimulationRadar:
    """The Radar of `day` in `currency`: a card for each of `instruments`
    eligible on `day` (`eligible_universe`) and for each of `benchmarks`
    (both map a Symbol to its currency).

    Raises the ports' unavailable errors when a source can't be asked."""
    ccy = {s.upper(): c for s, c in instruments.items()}
    bench_ccy = {s.upper(): c for s, c in benchmarks.items()}
    universe = eligible_universe(bars, list(ccy), day)
    symbols = list(dict.fromkeys([*universe, *bench_ccy]))
    start = window_start(day)
    closes = bars.get_closes(symbols, start=start, end=day) if symbols else {}
    events = splits.get_splits(symbols) if symbols else {}
    table = fx.rate_table([currency, *(ccy[s] for s in universe), *bench_ccy.values()], start, day)

    def card(symbol: str, from_ccy: str, benchmark: bool) -> SimulationCard:
        series = day_series(closes[symbol], events[symbol], from_ccy, currency, table, day)
        drawn = radar_card(symbol, series, day, benchmark=benchmark)
        kept = [(d, c) for d, c in zip(series.dates, series.close) if start <= d <= day]
        return SimulationCard(
            drawn, kept[0][1] if kept else None, tuple(d for d, _ in kept), tuple(c for _, c in kept)
        )

    return SimulationRadar(
        day=day,
        currency=currency,
        instruments={s: card(s, ccy[s], False) for s in universe},
        benchmarks={s: card(s, c, True) for s, c in bench_ccy.items()},
    )
