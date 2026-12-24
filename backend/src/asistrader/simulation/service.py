"""Simulations (GLOSSARY.md, ADR 0011): starting one, and finding a Player's.

A Simulation belongs to a Player: the user, or one of the user's API keys.
Its settings are fixed when it starts:

  * mode, Blind or Named;
  * Horizon, 3, 6 or 12 months;
  * Benchmark, one of the stored Benchmarks (`^GSPC` by default);
  * currency, the user's first Portfolio's (EUR without one), which every
    series is converted to, so what a Player sees is what it earns;
  * capital (10,000) and fee (0.1% of each fill);
  * start date: a random session of the Benchmark from 2016-01-01 to today
    minus the Horizon on which at least `MIN_ELIGIBLE_SHARE` of the
    candidates (`radar_store.candidates`) are eligible. A Named Simulation
    may choose it (its last session on or before the day chosen); a Blind
    one's stays hidden.

Starting records nothing else: no Transactions, no Simulated Portfolio (the
first Buy, #154). The route queues the start date's Radar once it commits
(`tasks.queue_simulation_radar`).

A user sees their own Simulations and their keys'; a key only its own.
"""

from __future__ import annotations

import math
import random
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from asistrader import market_data
from asistrader.auth.dependencies import Player
from asistrader.market_data.bars import Bars
from asistrader.models.db import Benchmark, Portfolio, Simulation, SimulationMode, SimulationStatus
from asistrader.simulation import backfill, radar_store
from asistrader.simulation.engine.universe import eligible_universe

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


def add_months(day: date, months: int) -> date:
    """`day` moved by `months` (negative for earlier), clamped to the
    target month's last day."""
    total = day.year * 12 + day.month - 1 + months
    year, month = divmod(total, 12)
    month += 1
    for d in range(day.day, 0, -1):
        try:
            return date(year, month, d)
        except ValueError:
            continue
    raise AssertionError("unreachable")


def horizon_date(simulation: Simulation) -> date:
    """The day the Simulation ends: its start date plus its Horizon."""
    return add_months(simulation.start_date, simulation.horizon_months)


def default_currency(db: Session, user_id: int) -> str:
    """The user's Portfolio currency (their first Portfolio's), else EUR."""
    currency = db.scalar(
        select(Portfolio.currency).where(Portfolio.user_id == user_id).order_by(Portfolio.id).limit(1)
    )
    return currency or DEFAULT_CURRENCY


def supported_currencies(db: Session) -> set[str]:
    """The currencies a Simulation may be in: those the history backfill
    covers (`backfill.currencies`) and USD, the anchor."""
    return {*backfill.currencies(db), "USD"}


def eligible_needed(candidates: Sequence[str]) -> int:
    """How many candidates must be eligible on a start date: at least 1."""
    return max(1, math.ceil(MIN_ELIGIBLE_SHARE * len(candidates) - 1e-9))


def choose_start_date(
    bars: Bars,
    benchmark: str,
    candidates: Sequence[str],
    horizon_months: int,
    today: date,
    rng: random.Random,
    chosen: date | None = None,
) -> date:
    """A session of `benchmark` from `FIRST_START_DAY` to `today` minus the
    Horizon with enough of `candidates` eligible: `chosen`'s last session on
    or before it, or a random one. Raises `NoStartDateError`."""
    last = add_months(today, -horizon_months)
    if chosen is not None and not FIRST_START_DAY <= chosen <= last:
        raise NoStartDateError(
            f"The start date must be from {FIRST_START_DAY.isoformat()} to {last.isoformat()}"
        )
    end = chosen or last
    sessions = bars.get_closes([benchmark], start=FIRST_START_DAY, end=end)[benchmark.upper()].dates
    if not sessions:
        raise NoStartDateError(f"{benchmark} has no sessions to start a Simulation on")
    if chosen is not None:
        tries = [sessions[-1]]
    else:
        tries = rng.sample(list(sessions), min(START_DATE_TRIES, len(sessions)))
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
    if settings.horizon_months not in HORIZONS:
        raise SimulationError(f"The Horizon must be one of {HORIZONS} months")
    if settings.start_date is not None and settings.mode is SimulationMode.BLIND:
        raise StartDateNotAllowedError("A Blind Simulation's start date is chosen for it, and hidden")
    benchmark = (settings.benchmark or DEFAULT_BENCHMARK).upper()
    if db.get(Benchmark, benchmark) is None:
        raise UnknownBenchmarkError(f"Unknown Benchmark: {benchmark}")
    currency = settings.currency or default_currency(db, player.user.id)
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
    )
    simulation = Simulation(
        user_id=player.user.id,
        api_key_id=player.api_key_id,
        mode=settings.mode,
        status=SimulationStatus.ACTIVE.value,
        horizon_months=settings.horizon_months,
        benchmark=benchmark,
        currency=currency,
        capital=settings.capital if settings.capital is not None else DEFAULT_CAPITAL,
        fee=settings.fee if settings.fee is not None else DEFAULT_FEE,
        start_date=start,
        simulation_date=start,
    )
    db.add(simulation)
    db.commit()
    db.refresh(simulation)
    return simulation


def _visible(player: Player):
    query = select(Simulation).where(Simulation.user_id == player.user.id)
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
