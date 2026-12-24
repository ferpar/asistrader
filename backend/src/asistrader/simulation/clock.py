"""A Simulation's clock (#154, ADR 0011): advancing its Simulation Date.

`advance` moves the Simulation Date by N Benchmark sessions: at least
`MIN_ADVANCE` (a week), or exactly what is left to the Horizon when fewer
remain, never past the Horizon (the last Benchmark session on or before
start + Horizon). Every pending order is closed as it moves (filled at its
next session, or unfilled: `orders.fill_pending`), so none is left pending
at the Horizon, where the status becomes `revealing`: no more choices (the
Reveal, #155). The route queues the new date's Radar after the commit, and
at the Horizon its Reveal. A Simulation can't be abandoned or deleted: one
left running rides to its Horizon (`ride_to_horizon`) once that much
calendar time has passed since it started, and is revealed then
(`simulation.reveal`), so every started Simulation counts.

Only the Benchmark's session dates after the Simulation Date are read here,
never their prices, and a Blind Simulation isn't told how many are left.
"""

from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy.orm import Session

from asistrader import market_data
from asistrader.models.db import Simulation, SimulationStatus
from asistrader.simulation import presentation
from asistrader.simulation.calendar import benchmark_sessions, horizon_date
from asistrader.simulation.orders import ChoiceError, ensure_active, ensure_player_choices, fill_pending, locked

#: The fewest Benchmark sessions an advance moves (a week), unless fewer are
#: left to the Horizon.
MIN_ADVANCE = 5


class AdvanceError(ChoiceError):
    pass


def sessions_to_horizon(db: Session, simulation: Simulation) -> tuple[date, ...]:
    """The Benchmark's sessions after the Simulation Date, up to the Horizon:
    the dates the clock can move to."""
    end = horizon_date(simulation.start_date, simulation.horizon_months)
    start = simulation.simulation_date + timedelta(days=1)
    if start > end:
        return ()
    return benchmark_sessions(market_data.bars(db), simulation.benchmark, start, end)


def advance(db: Session, simulation: Simulation, sessions: int) -> Simulation:
    """Move the Simulation Date `sessions` Benchmark sessions forward,
    closing every pending order; at the Horizon the Simulation becomes
    `revealing`. Committed. Raises `AdvanceError` for fewer than
    `MIN_ADVANCE` sessions (unless that is all that is left) or past the
    Horizon, and `BacktestChoiceError` for a Backtest (its rule's job moves
    it: `move`)."""
    ensure_player_choices(simulation)
    return move(db, simulation, sessions)


def move(db: Session, simulation: Simulation, sessions: int) -> Simulation:
    """`advance` for whoever makes the Simulation's choices: a Player's
    request, or a Backtest's job (#159)."""
    simulation = locked(db, simulation)
    ensure_active(simulation)
    ahead = sessions_to_horizon(db, simulation)
    if sessions > len(ahead):
        if presentation.is_blind(simulation):
            raise AdvanceError("The clock can't move past the Horizon")
        raise AdvanceError(f"Only {len(ahead)} sessions are left to the Horizon")
    if sessions < MIN_ADVANCE and sessions != len(ahead):
        raise AdvanceError(
            f"The clock moves at least {MIN_ADVANCE} sessions at a time "
            "(or all of them when fewer are left to the Horizon)"
        )
    return _move(db, simulation, ahead[sessions - 1], at_horizon=sessions == len(ahead))


def advance_to_horizon(db: Session, simulation: Simulation) -> Simulation:
    """Move the clock to the Horizon, every session left at once, as its
    Player asks (a Blind one can't count them), over REST or MCP. Committed;
    raises `SimulationNotActiveError` when it isn't active (checked under
    the lock), `BacktestChoiceError` for a Backtest."""
    ensure_player_choices(simulation)
    simulation = locked(db, simulation)
    ensure_active(simulation)
    return _to_horizon(db, simulation)


def ride_to_horizon(db: Session, simulation: Simulation) -> Simulation:
    """Move an active Simulation's clock to its Horizon, as an advance of
    every session left would: its pending orders closed, its Holdings held
    to the end. It becomes `revealing`. Committed; nothing for a Simulation
    no longer active (the daily ride past the Horizon in calendar time)."""
    simulation = locked(db, simulation)
    if simulation.status is not SimulationStatus.ACTIVE:
        return simulation
    return _to_horizon(db, simulation)


def _to_horizon(db: Session, simulation: Simulation) -> Simulation:
    """Move a locked, active Simulation to its Horizon."""
    ahead = sessions_to_horizon(db, simulation)
    return _move(db, simulation, ahead[-1] if ahead else simulation.simulation_date, at_horizon=True)


def _move(db: Session, simulation: Simulation, new_date: date, at_horizon: bool) -> Simulation:
    try:
        fill_pending(db, simulation, new_date)
    except Exception:
        db.rollback()
        raise
    simulation.simulation_date = new_date
    if at_horizon:
        simulation.status = SimulationStatus.REVEALING
    db.commit()
    db.refresh(simulation)
    return simulation
