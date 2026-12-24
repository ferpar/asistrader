"""What a Simulation shows its Player (ADR 0011): a pure mapping.

Stored Radars (`radar_store`) are the engine's cards, in the Simulation's
currency and as traded on their day. This turns them into what a Player
sees, by mode, from what `simulation.service` reads for it (the
instruments' facts, a Blind Simulation's aliases and price scales, the
sessions elapsed). It reads and writes nothing itself.

  * **Named**: the Symbols, with names, Markets and Exchanges, and real
    dates.
  * **Blind**: every instrument under its alias ("Instrument 17"), the
    Benchmark as "Benchmark A"; no symbol, name, currency, Market or
    Exchange; no calendar date; prices rebased to 100 (every absolute field
    — closes, SMAs, slopes, average changes, pivot prices — times the
    instrument's scale; ratios, percentages, RSI and the Momentum Score are
    unchanged by rebasing). And every card's session-indexed data on one
    grid: the Benchmark's last `BLIND_SESSIONS` sessions. Its RSI series is
    read on those sessions (carrying its last value over a session it didn't
    trade) and its pivots are placed on them, so neither a series' length
    nor its gaps show a Market's holidays or a listing's age. The card's
    figures are still computed on its whole window.

Two counts of sessions, never calendar days (which would show weekdays and
holidays):

  * a Simulation's `sessions_elapsed`: the Benchmark's sessions since the
    start date, up to the Simulation Date (0 at the start);
  * a card's `session_offset`: sessions back from the card's last close
    (0), negative before it.

Nothing after the Simulation Date reaches these: the stored cards end on it,
and dates on a Named card are on or before it.
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from asistrader.market_data.splits import Split
from asistrader.models.db import Simulation, SimulationMode
from asistrader.models.schemas import (
    SimulationCardSchema,
    SimulationDivergenceSchema,
    SimulationDivergencesSchema,
    SimulationLastCloseSchema,
    SimulationMomentumSchema,
    SimulationPivotSchema,
    SimulationPlayerSchema,
    SimulationPriceChangesSchema,
    SimulationRadarResponse,
    SimulationRegressionSchema,
    SimulationRegressionsSchema,
    SimulationRsiPivotsSchema,
    SimulationRsiSchema,
    SimulationSchema,
    SimulationSmaProportionSchema,
    SimulationSmaSchema,
)
from asistrader.simulation.calendar import horizon_date
from asistrader.simulation.engine.cards import RadarCard
from asistrader.simulation.engine.indicators import DivergenceLine, LinearRegression, RsiPivot
from asistrader.simulation.engine.radar import SimulationCard, SimulationRadar

INSTRUMENT = "instrument"
BENCHMARK = "benchmark"
BENCHMARK_ALIAS = "Benchmark A"
REBASED_TO = 100.0
#: The sessions every Blind card's series spans: the Momentum Score's year.
BLIND_SESSIONS = 253

#: A card's key: (`INSTRUMENT` or `BENCHMARK`, upper-cased Symbol).
Key = tuple[str, str]


@dataclass(frozen=True)
class Facts:
    """What a Named Simulation shows of an instrument besides its Symbol."""

    name: str | None = None
    market: str | None = None
    exchange: str | None = None


@dataclass(frozen=True)
class Disguise:
    """How a Blind Simulation shows an instrument: its alias number (None
    for the Benchmark) and the factor its prices are multiplied by (100 /
    its base, in the shown day's Split basis; None without a base)."""

    alias: int | None
    scale: float | None


def scale_on(base: float | None, base_day: date, day: date, splits: Iterable[Split]) -> float | None:
    """The factor a Blind Simulation multiplies an instrument's prices as
    traded on `day` by: 100 / its `base` (a close as traded on `base_day`)
    brought to `day`'s Split basis. None without a base."""
    if not base:
        return None
    factor = 1.0
    for split in splits:
        if base_day < split.date <= day:
            factor *= float(split.ratio)
        elif day < split.date <= base_day:
            factor /= float(split.ratio)
    return REBASED_TO * factor / base


def is_blind(simulation: Simulation) -> bool:
    return simulation.mode is SimulationMode.BLIND


def instrument_alias(number: int) -> str:
    return f"Instrument {number}"


def simulation_view(simulation: Simulation, radar_ready: bool, sessions_elapsed: int) -> SimulationSchema:
    blind = is_blind(simulation)
    key = simulation.api_key_rel
    return SimulationSchema(
        id=simulation.id,
        mode=simulation.mode,
        status=simulation.status,
        player=SimulationPlayerSchema(
            api_key_id=simulation.api_key_id, name=key.name if key is not None else None
        ),
        horizon_months=simulation.horizon_months,
        benchmark=BENCHMARK_ALIAS if blind else simulation.benchmark,
        currency=simulation.currency,
        capital=float(simulation.capital),
        fee=float(simulation.fee),
        sessions_elapsed=sessions_elapsed,
        start_date=None if blind else simulation.start_date,
        simulation_date=None if blind else simulation.simulation_date,
        horizon_date=None if blind else horizon_date(simulation.start_date, simulation.horizon_months),
        radar="ready" if radar_ready else "pending",
    )


# --- Cards -------------------------------------------------------------------


@dataclass(frozen=True)
class _Grid:
    """The sessions a Blind card's series is served on: the last
    `BLIND_SESSIONS` of `sessions` (the Benchmark's window)."""

    sessions: tuple[date, ...]

    @property
    def served(self) -> tuple[date, ...]:
        return self.sessions[-BLIND_SESSIONS:]

    def index(self, day: date) -> int:
        """`day`'s position in the served series: its last session on or
        before it, negative before the series starts."""
        return bisect_right(self.sessions, day) - 1 - (len(self.sessions) - len(self.served))

    def series(self, values: Sequence[float | None], dates: Sequence[date]) -> list[float | None]:
        """`values` (on `dates`) read on each served session, carrying the
        last one; None before the first."""
        out: list[float | None] = []
        for session in self.served:
            i = bisect_right(dates, session) - 1
            out.append(values[i] if i >= 0 else None)
        return out


@dataclass(frozen=True)
class _Look:
    """How one card is shown."""

    id: str
    scale: float | None
    grid: _Grid | None  # Blind: dates hidden, series on the grid
    symbol: str | None = None
    facts: Facts = Facts()

    def price(self, value: float | None) -> float | None:
        if value is None or self.scale is None:
            return None
        return value * self.scale


def _regression(lr: LinearRegression, look: _Look) -> SimulationRegressionSchema:
    return SimulationRegressionSchema(
        slope=look.price(lr.slope), slope_pct=lr.slope_pct, annualized_tir=lr.annualized_tir, r2=lr.r2
    )


def present_card(entry: SimulationCard, look: _Look) -> SimulationCardSchema:
    """`entry`'s card as `look` shows it."""
    card: RadarCard = entry.card
    grid = look.grid
    if grid is None:
        series = list(card.rsi.series)
    else:
        series = grid.series(card.rsi.series, entry.dates)
    last = len(series) - 1

    def pivot(p: RsiPivot) -> SimulationPivotSchema:
        index = grid.index(p.date) if grid is not None and p.date is not None else p.index
        return SimulationPivotSchema(
            index=index,
            rsi=p.rsi,
            price=look.price(p.price),
            date=None if grid is not None else p.date,
            session_offset=index - last,
        )

    def divergence(line: DivergenceLine | None) -> SimulationDivergenceSchema | None:
        if line is None:
            return None
        return SimulationDivergenceSchema(
            pivots=[pivot(p) for p in line.pivots],
            rsi_slope=line.rsi_slope,
            price_slope_pct=line.price_slope_pct,
            touch_count=line.touch_count,
            strength=line.strength,
        )

    sma, changes, lr, rsi, m = card.sma, card.price_changes, card.linear_regression, card.rsi, card.momentum
    return SimulationCardSchema(
        id=look.id,
        symbol=look.symbol,
        name=look.facts.name,
        market=look.facts.market,
        exchange=look.facts.exchange,
        last_close=None
        if card.last_close is None
        else SimulationLastCloseSchema(
            close=look.price(card.last_close.close),
            date=None if grid is not None else card.last_close.date,
            session_offset=0,
        ),
        sma=SimulationSmaSchema(
            sma5=look.price(sma.sma5),
            sma20=look.price(sma.sma20),
            sma50=look.price(sma.sma50),
            sma200=look.price(sma.sma200),
            structure=sma.structure,
            bullish_score=sma.bullish_score,
        ),
        sma_proportions=[
            SimulationSmaProportionSchema(key=p.key, value=look.price(p.value), position=p.position)
            for p in card.sma_proportions
        ],
        price_changes=SimulationPriceChangesSchema(
            avg_change_50d=look.price(changes.avg_change_50d),
            avg_change_pct_50d=changes.avg_change_pct_50d,
            avg_change_5d=look.price(changes.avg_change_5d),
            avg_change_pct_5d=changes.avg_change_pct_5d,
        ),
        linear_regression=SimulationRegressionsSchema(
            lr20=_regression(lr.lr20, look), lr50=_regression(lr.lr50, look), lr200=_regression(lr.lr200, look)
        ),
        rsi=SimulationRsiSchema(
            series=series,
            latest=rsi.latest,
            pivots=SimulationRsiPivotsSchema(
                highs=[pivot(p) for p in rsi.pivots.highs], lows=[pivot(p) for p in rsi.pivots.lows]
            ),
            divergence=SimulationDivergencesSchema(
                bearish=divergence(rsi.divergence.bearish), bullish=divergence(rsi.divergence.bullish)
            ),
        ),
        momentum=None
        if m is None
        else SimulationMomentumSchema(r1m=m.r1m, r3m=m.r3m, r6m=m.r6m, r1y=m.r1y, score=m.score),
        error=card.error,
    )


def shown_cards(simulation: Simulation, radar: SimulationRadar) -> dict[Key, SimulationCard]:
    """The cards a Simulation shows of `radar`: its instruments' and its
    Benchmark's (when the Radar has it)."""
    shown: dict[Key, SimulationCard] = {(INSTRUMENT, s): e for s, e in radar.instruments.items()}
    if simulation.benchmark in radar.benchmarks:
        shown[(BENCHMARK, simulation.benchmark)] = radar.benchmarks[simulation.benchmark]
    return shown


def _blind_grid(simulation: Simulation, radar: SimulationRadar) -> _Grid:
    entry = radar.benchmarks.get(simulation.benchmark)
    if entry is not None and entry.dates:
        return _Grid(entry.dates)
    # No Benchmark card: every instrument's sessions.
    return _Grid(tuple(sorted({d for e in radar.instruments.values() for d in e.dates})))


def radar_view(
    simulation: Simulation,
    radar: SimulationRadar | None,
    sessions_elapsed: int,
    *,
    facts: Mapping[Key, Facts] | None = None,
    disguises: Mapping[Key, Disguise] | None = None,
) -> SimulationRadarResponse:
    """The Simulation Date's Radar as the Simulation's Player sees it, or
    `pending` without one. A Named Simulation's takes its instruments'
    `facts`; a Blind one's needs every shown card's `disguises`."""
    blind = is_blind(simulation)
    instruments: list[SimulationCardSchema] = []
    benchmark: SimulationCardSchema | None = None
    if radar is not None:
        shown = shown_cards(simulation, radar)
        if blind:
            grid = _blind_grid(simulation, radar)
            disguised = disguises or {}

            def look(key: Key) -> _Look:
                d = disguised[key]
                name = instrument_alias(d.alias) if key[0] == INSTRUMENT else BENCHMARK_ALIAS
                return _Look(name, d.scale, grid)

            order = sorted(radar.instruments, key=lambda s: disguised[(INSTRUMENT, s)].alias)
        else:
            known = facts or {}

            def look(key: Key) -> _Look:
                return _Look(key[1], 1.0, None, symbol=key[1], facts=known.get(key, Facts()))

            order = sorted(radar.instruments)
        instruments = [present_card(shown[(INSTRUMENT, s)], look((INSTRUMENT, s))) for s in order]
        key = (BENCHMARK, simulation.benchmark)
        if key in shown:
            benchmark = present_card(shown[key], look(key))
    return SimulationRadarResponse(
        simulation_id=simulation.id,
        status="pending" if radar is None else "ready",
        sessions_elapsed=sessions_elapsed,
        date=None if blind else simulation.simulation_date,
        instruments=instruments,
        benchmark=benchmark,
    )
