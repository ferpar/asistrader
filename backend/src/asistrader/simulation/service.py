"""Simulations (GLOSSARY.md, ADR 0011): starting one, and finding a Player's.

A Simulation belongs to a Player: the user, or one of the user's API keys.
Its settings are fixed when it starts:

  * mode, Blind or Named;
  * Horizon, 3, 6 or 12 months;
  * Benchmark, one of the stored Benchmarks (`^GSPC` by default);
  * currency, the user's first Portfolio's (EUR without one, or when a
    Simulation can't be in it), which every series is converted to, so what
    a Player sees is what it earns;
  * capital (10,000) and fee (0.1% of each fill);
  * start date: a random session of the Benchmark from 2016-01-01 to today
    minus the Horizon on which at least `MIN_ELIGIBLE_SHARE` of the
    candidates (`radar_store.candidates`) are eligible, whose window (start
    to Horizon) overlaps none already revealed to the Player
    (`reveal.revealed_windows`, #155). A Named
    Simulation may choose it (its last session on or before the day
    chosen); a Blind one's stays hidden.

Starting also creates its Simulated Portfolio, the capital as its one
Deposit (`simulated_portfolio.create_portfolio`; its Buys and Sells are
`orders`'s, its clock `clock`'s). The route queues the start date's Radar once it commits
(`tasks.queue_simulation_radar`).

An agent (an API key) always plays Blind (#156): it knows market history
far better than a user, so names and dates would be worth more to it.

A user sees their own Simulations and their keys'; a key only its own.

What a Player sees is mapped by `presentation`, from what this reads for it
(`simulation_views`, `radar_response`): the sessions elapsed, a Named
Simulation's instrument facts, and a Blind one's aliases and price scales,
which this assigns (the only write a read makes).
"""

from __future__ import annotations

import math
import random
from bisect import bisect_right
from collections import defaultdict
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from asistrader import market_data
from asistrader.auth.dependencies import Player
from asistrader.market_data.bars import Bars
from asistrader.models.db import (
    Benchmark,
    Portfolio,
    Simulation,
    SimulationInstrument,
    SimulationMode,
    SimulationStatus,
    Ticker,
)
from asistrader.models.schemas import SimulationRadarResponse, SimulationSchema
from asistrader.simulation import backfill, presentation, radar_store, reveal, simulated_portfolio
from asistrader.simulation.calendar import add_months, benchmark_sessions, horizon_date
from asistrader.simulation.engine.radar import SimulationRadar
from asistrader.simulation.engine.universe import eligible_universe
from asistrader.simulation.presentation import BENCHMARK, INSTRUMENT, Disguise, Facts, Key

__all__ = ["add_months"]

FIRST_START_DAY = date(2016, 1, 1)
HORIZONS = (3, 6, 12)
DEFAULT_BENCHMARK = "^GSPC"
DEFAULT_CURRENCY = backfill.SIMULATION_CURRENCY
DEFAULT_CAPITAL = Decimal("10000")
DEFAULT_FEE = Decimal("0.001")

#: The share of the candidates that must be eligible on a start date.
MIN_ELIGIBLE_SHARE = 0.5
#: Random sessions tried for a start date before giving up.
START_DATE_TRIES = 20


class SimulationError(Exception):
    """A Simulation can't be started with these settings."""


class UnknownBenchmarkError(SimulationError):
    pass


class UnsupportedCurrencyError(SimulationError):
    pass


class StartDateNotAllowedError(SimulationError):
    pass


class AgentsPlayBlindError(SimulationError):
    """An agent (an API key) asked for a Named Simulation."""


class NoStartDateError(SimulationError):
    """No session in range has enough of the universe eligible."""


class SimulationNotFoundError(Exception):
    pass


@dataclass(frozen=True)
class SimulationSettings:
    """What a Player asks for; None takes the default."""

    mode: SimulationMode
    horizon_months: int
    benchmark: str | None = None
    currency: str | None = None
    capital: Decimal | None = None
    fee: Decimal | None = None
    start_date: date | None = None


def default_currency(db: Session, user_id: int) -> str:
    """The user's Portfolio currency (their first Portfolio's) when a
    Simulation may be in it, else EUR."""
    currency = db.scalar(
        select(Portfolio.currency)
        .where(Portfolio.user_id == user_id, Portfolio.simulated.is_(False))
        .order_by(Portfolio.id)
        .limit(1)
    )
    return currency if currency in supported_currencies(db) else DEFAULT_CURRENCY


def supported_currencies(db: Session) -> set[str]:
    """The currencies a Simulation may be in: those the history backfill
    covers (`backfill.currencies`) and USD, the anchor."""
    return {*backfill.currencies(db), "USD"}


def eligible_needed(candidates: Sequence[str]) -> int:
    """How many candidates must be eligible on a start date: at least 1."""
    return max(1, math.ceil(MIN_ELIGIBLE_SHARE * len(candidates) - 1e-9))


def overlaps(start: date, horizon_months: int, windows: Iterable[tuple[date, date]]) -> bool:
    """Whether a Simulation from `start` to its Horizon would share a day
    with any of `windows` (start, Horizon), ends included."""
    end = horizon_date(start, horizon_months)
    return any(other_start <= end and start <= other_end for other_start, other_end in windows)


def choose_start_date(
    bars: Bars,
    benchmark: str,
    candidates: Sequence[str],
    horizon_months: int,
    today: date,
    rng: random.Random,
    chosen: date | None = None,
    revealed: Collection[tuple[date, date]] = (),
) -> date:
    """A session of `benchmark` from `FIRST_START_DAY` to `today` minus the
    Horizon with enough of `candidates` eligible: `chosen`'s last session on
    or before it, or a random one whose window (it to its Horizon) overlaps
    none of the `revealed` windows (start, Horizon). Raises
    `NoStartDateError`."""
    last = add_months(today, -horizon_months)
    if chosen is not None and not FIRST_START_DAY <= chosen <= last:
        raise NoStartDateError(
            f"The start date must be from {FIRST_START_DAY.isoformat()} to {last.isoformat()}"
        )
    end = chosen or last
    sessions = benchmark_sessions(bars, benchmark, FIRST_START_DAY, end)
    if not sessions:
        raise NoStartDateError(f"{benchmark} has no sessions to start a Simulation on")
    if chosen is not None:
        tries = [sessions[-1]]
    else:
        pool = [d for d in sessions if not overlaps(d, horizon_months, revealed)]
        tries = rng.sample(pool, min(START_DATE_TRIES, len(pool)))
    needed = eligible_needed(candidates)
    for day in tries:
        if len(eligible_universe(bars, candidates, day)) >= needed:
            return day
    if chosen is not None:
        raise NoStartDateError(
            f"Too few instruments have the history a Simulation needs on {tries[0].isoformat()}"
        )
    raise NoStartDateError("No start date found with enough instruments' history")


def start_simulation(
    db: Session,
    player: Player,
    settings: SimulationSettings,
    *,
    today: date | None = None,
    rng: random.Random | None = None,
) -> Simulation:
    """Start a Simulation for `player` with `settings` (defaults filled in),
    committed. Raises a `SimulationError` for settings it can't start with,
    and the Bars port's unavailable error."""
    if player.api_key is not None and settings.mode is not SimulationMode.BLIND:
        raise AgentsPlayBlindError("An agent always plays Blind")
    if settings.start_date is not None and settings.mode is SimulationMode.BLIND:
        raise StartDateNotAllowedError("A Blind Simulation's start date is chosen for it, and hidden")
    simulation = new_simulation(
        db,
        player.user.id,
        settings,
        today=today,
        rng=rng,
        revealed=reveal.revealed_windows(db, player),
        api_key_id=player.api_key_id,
    )
    db.commit()
    db.refresh(simulation)
    return simulation


def new_simulation(
    db: Session,
    user_id: int,
    settings: SimulationSettings,
    *,
    today: date | None = None,
    rng: random.Random | None = None,
    revealed: Collection[tuple[date, date]] = (),
    api_key_id: int | None = None,
    selection_rule_id: int | None = None,
) -> Simulation:
    """A Simulation with `settings` (defaults filled in) and its Simulated
    Portfolio, for the user's key or Selection Rule (`api_key_id`,
    `selection_rule_id`; neither: the user), flushed, not committed. Raises a
    `SimulationError` for settings it can't start with."""
    if settings.horizon_months not in HORIZONS:
        raise SimulationError(f"The Horizon must be one of {HORIZONS} months")
    benchmark = (settings.benchmark or DEFAULT_BENCHMARK).upper()
    if db.get(Benchmark, benchmark) is None:
        raise UnknownBenchmarkError(f"Unknown Benchmark: {benchmark}")
    currency = settings.currency or default_currency(db, user_id)
    if currency not in supported_currencies(db):
        raise UnsupportedCurrencyError(f"Unsupported currency: {currency}")

    start = choose_start_date(
        market_data.bars(db),
        benchmark,
        list(radar_store.candidates(db)),
        settings.horizon_months,
        today or date.today(),
        rng or random.SystemRandom(),
        settings.start_date,
        revealed=revealed,
    )
    simulation = Simulation(
        user_id=user_id,
        api_key_id=api_key_id,
        selection_rule_id=selection_rule_id,
        mode=settings.mode,
        status=SimulationStatus.ACTIVE,
        horizon_months=settings.horizon_months,
        benchmark=benchmark,
        currency=currency,
        capital=settings.capital if settings.capital is not None else DEFAULT_CAPITAL,
        fee=settings.fee if settings.fee is not None else DEFAULT_FEE,
        start_date=start,
        simulation_date=start,
    )
    db.add(simulation)
    db.flush()
    simulated_portfolio.create_portfolio(db, simulation)
    return simulation


def _visible(player: Player):
    query = (
        select(Simulation)
        .where(Simulation.user_id == player.user.id)
        .options(
            selectinload(Simulation.api_key_rel),
            selectinload(Simulation.selection_rule_rel),
            selectinload(Simulation.backtest),
        )
    )
    if player.api_key is not None:
        query = query.where(Simulation.api_key_id == player.api_key.id)
    return query


def list_simulations(db: Session, player: Player) -> list[Simulation]:
    """The Player's Simulations, newest first: a user's own and their keys',
    a key's own."""
    return list(db.scalars(_visible(player).order_by(Simulation.id.desc())))


def get_simulation(db: Session, player: Player, simulation_id: int) -> Simulation:
    """One of the Player's Simulations; `SimulationNotFoundError` otherwise."""
    simulation = db.scalar(_visible(player).where(Simulation.id == simulation_id))
    if simulation is None:
        raise SimulationNotFoundError(f"Simulation {simulation_id} not found")
    return simulation


# --- What a Player sees ------------------------------------------------------


def sessions_elapsed(bars: Bars, simulations: Iterable[Simulation]) -> dict[int, int]:
    """Each Simulation's Benchmark sessions after its start date, up to its
    Simulation Date (0 at the start): one Bars read per Benchmark."""
    out: dict[int, int] = {}
    moved: dict[str, list[Simulation]] = defaultdict(list)
    for simulation in simulations:
        out[simulation.id] = 0
        if simulation.simulation_date > simulation.start_date:
            moved[simulation.benchmark].append(simulation)
    for benchmark, group in moved.items():
        sessions = benchmark_sessions(
            bars, benchmark, min(s.start_date for s in group), max(s.simulation_date for s in group)
        )
        for s in group:
            out[s.id] = bisect_right(sessions, s.simulation_date) - bisect_right(sessions, s.start_date)
    return out


def simulation_views(db: Session, simulations: Sequence[Simulation]) -> list[SimulationSchema]:
    """`simulations` as their Players see them, in a few queries: a
    revealed one with its scores."""
    ready = radar_store.stored_pairs(db, {(s.simulation_date, s.currency) for s in simulations})
    elapsed = sessions_elapsed(market_data.bars(db), simulations)
    scores = reveal.stored_many(db, simulations)
    return [
        presentation.simulation_view(
            s, (s.simulation_date, s.currency) in ready, elapsed[s.id], scores.get(s.id)
        )
        for s in simulations
    ]


def _exchange(tradingview_code: str | None) -> str | None:
    if not tradingview_code or ":" not in tradingview_code:
        return None
    return tradingview_code.split(":", 1)[0]


def instrument_facts(db: Session, simulation: Simulation, radar: SimulationRadar) -> dict[Key, Facts]:
    """What a Named Simulation shows of its Radar's instruments and its
    Benchmark: names, Markets and Exchanges (the facts copied into
    `tickers` and `benchmarks`)."""
    facts: dict[Key, Facts] = {}
    if radar.instruments:
        for symbol, name, country, code in db.execute(
            select(Ticker.symbol, Ticker.name, Ticker.listing_country, Ticker.tradingview_code).where(
                Ticker.symbol.in_(list(radar.instruments))
            )
        ):
            facts[(INSTRUMENT, symbol.upper())] = Facts(name, country, _exchange(code))
    for symbol, name, country, code in db.execute(
        select(Benchmark.symbol, Benchmark.name, Benchmark.listing_country, Benchmark.tradingview_code).where(
            Benchmark.symbol == simulation.benchmark
        )
    ):
        facts[(BENCHMARK, symbol.upper())] = Facts(name, country, _exchange(code))
    return facts


def assign_disguises(
    db: Session, simulation: Simulation, radar: SimulationRadar, rng: random.Random
) -> dict[Key, SimulationInstrument]:
    """A Blind Simulation's alias and base of every card it shows of
    `radar`, assigning (and committing) the missing ones: new aliases in a
    shuffled order after the existing ones, so they don't follow the
    Symbols; a base is the first close of the card window it is first shown
    in, on `radar.day`. Two reads racing to assign them: the loser reads the
    winner's."""
    shown = presentation.shown_cards(simulation, radar)
    for _ in range(3):
        rows = {
            (r.kind, r.symbol): r
            for r in db.scalars(
                select(SimulationInstrument).where(SimulationInstrument.simulation_id == simulation.id)
            )
        }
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


def disguises(
    db: Session, simulation: Simulation, radar: SimulationRadar, rng: random.Random
) -> dict[Key, Disguise]:
    """How a Blind Simulation shows each card of `radar`: its alias, and
    100 / its base, the base brought to `radar.day`'s Split basis (a base
    set on an earlier day is divided by the ratios of the Splits since)."""
    rows = assign_disguises(db, simulation, radar, rng)
    earlier = sorted({r.symbol for r in rows.values() if r.base_day < radar.day})
    events = market_data.splits(db).get_splits(earlier) if earlier else {}

    return {
        key: Disguise(
            row.alias,
            presentation.scale_on(row.base, row.base_day, radar.day, events.get(row.symbol.upper(), ())),
        )
        for key, row in rows.items()
    }


def radar_response(
    db: Session, simulation: Simulation, rng: random.Random | None = None
) -> SimulationRadarResponse:
    """The Simulation Date's Radar as the Simulation's Player sees it:
    `pending` while it isn't stored. Never computes it."""
    radar = radar_store.stored(db, simulation.simulation_date, simulation.currency)
    elapsed = sessions_elapsed(market_data.bars(db), [simulation])[simulation.id]
    if radar is None:
        return presentation.radar_view(simulation, None, elapsed)
    if presentation.is_blind(simulation):
        return presentation.radar_view(
            simulation, radar, elapsed, disguises=disguises(db, simulation, radar, rng or random.SystemRandom())
        )
    return presentation.radar_view(simulation, radar, elapsed, facts=instrument_facts(db, simulation, radar))
