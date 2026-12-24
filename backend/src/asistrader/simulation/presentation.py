"""What a Simulation shows its Player (ADR 0011).

Stored Radars (`radar_store`) are the engine's cards, in the Simulation's
currency and as traded on their day. This turns them into what a Player
sees, by mode:

  * **Named**: the Symbols, with names, Markets and Exchanges from the
    instruments' facts (the `tickers`/`benchmarks` copy), and real dates.
  * **Blind**: every instrument under a stable alias ("Instrument 17",
    numbered in a shuffled order so aliases don't follow the Symbols), the
    Benchmark as "Benchmark A"; no symbol, name, currency, Market or
    Exchange; no calendar date (a card counts `day`s back from its last
    close, in sessions, so no holiday calendar shows); and prices rebased to
    100: every absolute field (closes, SMAs, slopes, average changes, pivot
    prices) scaled by 100 / base, where base is the instrument's first close
    in the window of the first Radar it was shown on (the start date's, for
    the instruments eligible then), fixed for the Simulation
    (`SimulationInstrument`). Ratios, percentages, RSI and the Momentum
    Score are unchanged by rebasing.

A base is in its day's Split basis. On a later Simulation Date, the Splits
between its day and then are applied to it, so a Split never shows as a jump.

Nothing after the Simulation Date reaches these: the stored cards end on it,
and dates on a Named card are on or before it.
"""

from __future__ import annotations

import random
from collections.abc import Callable, Mapping
from datetime import date

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from asistrader import market_data
from asistrader.models.db import Benchmark, Simulation, SimulationInstrument, SimulationMode, Ticker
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
from asistrader.simulation.engine.cards import RadarCard
from asistrader.simulation.engine.indicators import DivergenceLine, LinearRegression, RsiPivot
from asistrader.simulation.engine.radar import SimulationCard, SimulationRadar
from asistrader.simulation.service import horizon_date

INSTRUMENT = "instrument"
BENCHMARK = "benchmark"
BENCHMARK_ALIAS = "Benchmark A"
REBASED_TO = 100.0


def is_blind(simulation: Simulation) -> bool:
    return simulation.mode is SimulationMode.BLIND


def instrument_alias(number: int) -> str:
    return f"Instrument {number}"


def elapsed_days(simulation: Simulation) -> int:
    """The Simulation Date as calendar days since the start."""
    return (simulation.simulation_date - simulation.start_date).days


def simulation_view(simulation: Simulation, radar_ready: bool) -> SimulationSchema:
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
        day=elapsed_days(simulation),
        start_date=None if blind else simulation.start_date,
        simulation_date=None if blind else simulation.simulation_date,
        horizon_date=None if blind else horizon_date(simulation),
        radar="ready" if radar_ready else "pending",
    )


# --- Cards -------------------------------------------------------------------


class _Look:
    """How one card is shown: its identity, the price scale, and whether
    dates are shown."""

    def __init__(
        self,
        id: str,
        scale: float | None,
        dated: bool,
        symbol: str | None = None,
        name: str | None = None,
        market: str | None = None,
        exchange: str | None = None,
    ) -> None:
        self.id, self.scale, self.dated = id, scale, dated
        self.symbol, self.name, self.market, self.exchange = symbol, name, market, exchange

    def price(self, value: float | None) -> float | None:
        if value is None or self.scale is None:
            return None
        return value * self.scale


def _regression(lr: LinearRegression, look: _Look) -> SimulationRegressionSchema:
    return SimulationRegressionSchema(
        slope=look.price(lr.slope), slope_pct=lr.slope_pct, annualized_tir=lr.annualized_tir, r2=lr.r2
    )


def present_card(card: RadarCard, look: _Look) -> SimulationCardSchema:
    """`card` as `look` shows it."""
    last_index = len(card.rsi.series) - 1

    def pivot(p: RsiPivot) -> SimulationPivotSchema:
        return SimulationPivotSchema(
            index=p.index,
            rsi=p.rsi,
            price=look.price(p.price),
            date=p.date if look.dated else None,
            day=p.index - last_index,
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
        name=look.name,
        market=look.market,
        exchange=look.exchange,
        last_close=None
        if card.last_close is None
        else SimulationLastCloseSchema(
            close=look.price(card.last_close.close),
            date=card.last_close.date if look.dated else None,
            day=0,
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
            series=list(rsi.series),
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


# --- Named -------------------------------------------------------------------


def _exchange(tradingview_code: str | None) -> str | None:
    if not tradingview_code or ":" not in tradingview_code:
        return None
    return tradingview_code.split(":", 1)[0]


def _named(
    db: Session, simulation: Simulation, radar: SimulationRadar
) -> tuple[list[SimulationCardSchema], SimulationCardSchema | None]:
    facts: dict[tuple[str, str], tuple[str | None, str | None, str | None]] = {}
    if radar.instruments:
        for symbol, name, country, code in db.execute(
            select(Ticker.symbol, Ticker.name, Ticker.listing_country, Ticker.tradingview_code).where(
                Ticker.symbol.in_(list(radar.instruments))
            )
        ):
            facts[(INSTRUMENT, symbol.upper())] = (name, country, _exchange(code))
    for symbol, name, country, code in db.execute(
        select(Benchmark.symbol, Benchmark.name, Benchmark.listing_country, Benchmark.tradingview_code).where(
            Benchmark.symbol == simulation.benchmark
        )
    ):
        facts[(BENCHMARK, symbol.upper())] = (name, country, _exchange(code))

    def look(kind: str, symbol: str) -> _Look:
        name, market, exchange = facts.get((kind, symbol), (None, None, None))
        return _Look(symbol, 1.0, True, symbol=symbol, name=name, market=market, exchange=exchange)

    instruments = [
        present_card(radar.instruments[s].card, look(INSTRUMENT, s)) for s in sorted(radar.instruments)
    ]
    entry = radar.benchmarks.get(simulation.benchmark)
    benchmark = None if entry is None else present_card(entry.card, look(BENCHMARK, simulation.benchmark))
    return instruments, benchmark


# --- Blind -------------------------------------------------------------------


def _disguises(
    db: Session, simulation: Simulation, radar: SimulationRadar, rng: random.Random
) -> dict[tuple[str, str], SimulationInstrument]:
    """The Simulation's alias and base of every card on `radar`, assigning
    the missing ones (new aliases in a shuffled order, after the existing
    ones). Two reads racing to assign them: the loser reads the winner's."""
    for _ in range(3):
        rows = {
            (r.kind, r.symbol): r
            for r in db.scalars(
                select(SimulationInstrument).where(SimulationInstrument.simulation_id == simulation.id)
            )
        }
        shown: dict[tuple[str, str], SimulationCard] = {(INSTRUMENT, s): e for s, e in radar.instruments.items()}
        if simulation.benchmark in radar.benchmarks:
            shown[(BENCHMARK, simulation.benchmark)] = radar.benchmarks[simulation.benchmark]
        missing = [k for k in shown if k not in rows]
        if not missing:
            return rows
        rng.shuffle(missing)
        next_alias = 1 + max((r.alias for r in rows.values() if r.alias is not None), default=0)
        for kind, symbol in missing:
            alias = None
            if kind == INSTRUMENT:
                alias, next_alias = next_alias, next_alias + 1
            db.add(
                SimulationInstrument(
                    simulation_id=simulation.id,
                    kind=kind,
                    symbol=symbol,
                    alias=alias,
                    base=shown[(kind, symbol)].first_close,
                    base_day=radar.day,
                )
            )
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
    raise RuntimeError(f"Couldn't assign Simulation {simulation.id}'s aliases")


def _split_factors(
    db: Session, rows: Mapping[tuple[str, str], SimulationInstrument], day: date
) -> Callable[[SimulationInstrument], float]:
    """For a base set on an earlier day: the product of its instrument's
    Split ratios after that day, up to `day` (its basis then)."""
    earlier = sorted({r.symbol for r in rows.values() if r.base_day < day})
    events = market_data.splits(db).get_splits(earlier) if earlier else {}

    def factor(row: SimulationInstrument) -> float:
        f = 1.0
        for split in events.get(row.symbol.upper(), ()):
            if row.base_day < split.date <= day:
                f *= float(split.ratio)
        return f

    return factor


def _blind(
    db: Session, simulation: Simulation, radar: SimulationRadar, rng: random.Random
) -> tuple[list[SimulationCardSchema], SimulationCardSchema | None]:
    rows = _disguises(db, simulation, radar, rng)
    split_factor = _split_factors(db, rows, radar.day)

    def scale(row: SimulationInstrument) -> float | None:
        if not row.base:
            return None
        return REBASED_TO * split_factor(row) / row.base

    by_alias = sorted(radar.instruments, key=lambda s: rows[(INSTRUMENT, s)].alias)
    instruments = []
    for symbol in by_alias:
        row = rows[(INSTRUMENT, symbol)]
        instruments.append(
            present_card(radar.instruments[symbol].card, _Look(instrument_alias(row.alias), scale(row), False))
        )
    benchmark: SimulationCardSchema | None = None
    entry = radar.benchmarks.get(simulation.benchmark)
    if entry is not None:
        row = rows[(BENCHMARK, simulation.benchmark)]
        benchmark = present_card(entry.card, _Look(BENCHMARK_ALIAS, scale(row), False))
    return instruments, benchmark


def radar_view(
    db: Session,
    simulation: Simulation,
    radar: SimulationRadar | None,
    rng: random.Random | None = None,
) -> SimulationRadarResponse:
    """The Simulation Date's Radar as the Simulation's Player sees it, or
    `pending` without one."""
    blind = is_blind(simulation)
    instruments: list[SimulationCardSchema] = []
    benchmark: SimulationCardSchema | None = None
    if radar is not None:
        if blind:
            instruments, benchmark = _blind(db, simulation, radar, rng or random.SystemRandom())
        else:
            instruments, benchmark = _named(db, simulation, radar)
    return SimulationRadarResponse(
        simulation_id=simulation.id,
        status="pending" if radar is None else "ready",
        day=elapsed_days(simulation),
        date=None if blind else simulation.simulation_date,
        instruments=instruments,
        benchmark=benchmark,
    )
