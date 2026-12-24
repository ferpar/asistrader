"""Backtests (#159, GLOSSARY.md, ADR 0011): a Selection Rule applied from a
past start date to a Horizon, with no human choices.

A Backtest is a Named Simulation whose Player is the Selection Rule
(`Simulation.selection_rule_id`): same settings (Horizon 3/6/12 months,
Benchmark, currency, capital, fee, a chosen start date), Simulated
Portfolio, orders, fills, clock and Reveal as any Simulation's. Starting
one copies the rule as it is then (`simulation_backtests`: the Preset's
name and config, N, the cadence), so editing the rule or its Preset later
changes no past Backtest; a Preset with trade settings (trade filters,
the flat view, a trade sort key) is refused (`selection_rules.usable_preset`).
Nobody places, cancels or advances its orders by hand
(`orders.BacktestChoiceError`).

**Running.** On the `simulation` queue (`tasks.run_backtest_step`), one job
per rebalance date, so a Player's Radar never waits behind a whole
Backtest. On its date D (`run_step`):

  1. D's Radar in the Backtest's currency: the stored one, computed and
     stored first when missing (`radar_store.compute_and_store`), shared
     with every Simulation on D;
  2. the rule's Preset applied to its instrument cards and the top N taken
     (`engine.selection.selection`; the search also matches names, as on the
     live Radar);
  3. orders placed on D (`engine.selection.rebalance`): a Sell of every
     holding that left the top N, whole; a Buy of every entrant, each an
     equal share of the Cash plus the leavers' value at D's close, per free
     slot (N less the names kept; a slot without an entrant stays Cash);
     the names kept aren't traded;
  4. the clock moved `rebalance_sessions` Benchmark sessions (or what is
     left to the Horizon), which fills them at each instrument's next
     session's open with the fee, Sells before Buys, never beyond the Cash
     (`orders.fill_pending`), in fractional units like the baselines it is
     compared with (whole units are a human Player's rule): the last Buy
     of a date gets what the Sells actually raised.

Then the job queues the next date's step, or, at the Horizon, the Reveal
(`reveal`: the same scoring and baselines, the top N by Vigor with the
rule's N). A step is idempotent: it runs only while the Backtest is
`active` on that date. When its last retry fails, `mark_failed` makes the
Backtest `reveal_failed` with the reason, listed unscored like a failed
Reveal. The daily `reveal_stale_simulations` re-queues the step of every
running Backtest (`running`), in case a job was lost; it never rides one
to its Horizon.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_DOWN, Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from asistrader.models.db import (
    Simulation,
    SimulationBacktest,
    SimulationMode,
    SimulationOrder,
    SimulationOrderSide,
    SimulationOrderStatus,
    SimulationStatus,
    Ticker,
)
from asistrader.simulation import clock, radar_store, reveal, selection_rules, service
from asistrader.simulation.engine.selection import SelectionRule, closes, rebalance, selection
from asistrader.simulation.orders import locked
from asistrader.simulation.service import SimulationSettings
from asistrader.simulation.simulated_portfolio import cash, holdings, quantize

logger = logging.getLogger(__name__)


class RadarMissingError(RuntimeError):
    """A rebalance date's Radar isn't stored after computing it."""


@dataclass(frozen=True)
class BacktestSettings:
    """What a Backtest is asked for; None takes the Simulation's default."""

    start_date: date
    horizon_months: int
    benchmark: str | None = None
    currency: str | None = None
    capital: Decimal | None = None
    fee: Decimal | None = None


def start_backtest(
    db: Session, user_id: int, rule_id: int, settings: BacktestSettings, *, today: date | None = None
) -> Simulation:
    """Start a Backtest of the user's rule `rule_id`, committed: a Named
    Simulation from the last Benchmark session on or before the start date,
    with the rule as it is now. The route queues its first step. Raises
    `SelectionRuleNotFoundError`, a `SelectionRuleError` (its Preset is gone
    or uses trade settings) or a `SimulationError`."""
    rule = selection_rules.get_rule(db, user_id, rule_id)
    preset = selection_rules.usable_preset(db, user_id, rule.preset_id)
    simulation = service.new_simulation(
        db,
        user_id,
        SimulationSettings(
            mode=SimulationMode.NAMED,
            horizon_months=settings.horizon_months,
            benchmark=settings.benchmark,
            currency=settings.currency,
            capital=settings.capital,
            fee=settings.fee,
            start_date=settings.start_date,
        ),
        today=today,
        selection_rule_id=rule.id,
    )
    db.add(
        SimulationBacktest(
            simulation_id=simulation.id,
            preset_name=preset.name,
            preset_config=dict(preset.config or {}),
            top_n=rule.top_n,
            rebalance_sessions=rule.rebalance_sessions,
        )
    )
    db.commit()
    db.refresh(simulation)
    return simulation


def _due(simulation: Simulation | None, day: date) -> bool:
    return (
        simulation is not None
        and simulation.backtest is not None
        and simulation.status is SimulationStatus.ACTIVE
        and simulation.simulation_date == day
    )


def engine_rule(backtest: SimulationBacktest) -> SelectionRule:
    return SelectionRule(
        preset_config=backtest.preset_config or {},
        top_n=backtest.top_n,
        rebalance_sessions=backtest.rebalance_sessions,
    )


def run_step(db: Session, simulation_id: int, day: date) -> Simulation | None:
    """Rebalance a Backtest on `day` and move its clock to the next
    rebalance date (or its Horizon, where it becomes `revealing`).
    Committed. Returns the Backtest, or None when it isn't due on `day`
    (done already, or not running). Raises the market-data ports'
    unavailable errors (the job retries)."""
    simulation = db.get(Simulation, simulation_id)
    if not _due(simulation, day):
        return None
    radar_store.compute_and_store(db, day, simulation.currency)
    radar = radar_store.stored(db, day, simulation.currency)
    if radar is None:
        # Stored or computed just above: never leave the Backtest active doing nothing.
        raise RadarMissingError(f"The Radar of {day.isoformat()} in {simulation.currency} isn't stored")
    simulation = locked(db, simulation)
    if not _due(simulation, day):
        db.rollback()
        return None

    backtest = simulation.backtest
    rule = engine_rule(backtest)
    stored_symbol = {s.upper(): s for s in radar_store.candidates(db)}
    cards = []
    for symbol, card in radar.instruments.items():
        if symbol.upper() in stored_symbol:
            cards.append(card.card)
        else:
            # A shared Radar may hold an instrument no longer a candidate (its
            # ticker deleted, or its currency unknown): it can't be ordered.
            logger.warning("Backtest %d on %s: %s isn't a candidate any more, skipped", simulation.id, day, symbol)
    names = dict(
        db.execute(select(Ticker.symbol, Ticker.name).where(Ticker.symbol.in_(list(stored_symbol.values()))))
        .tuples()
        .all()
    )
    target = selection(rule, cards, names)
    owned = holdings(db, simulation)
    held = {s.upper(): units for s, units in owned.items()}
    stored_symbol.update({s.upper(): s for s in owned})
    plan = rebalance(target, held, cash(db, simulation), closes(cards), rule.top_n)

    top = f"top {rule.top_n} of {backtest.preset_name}"
    for symbol in plan.sells:
        _order(simulation, SimulationOrderSide.SELL, stored_symbol[symbol], f"Left the {top}", units=held[symbol])
    for symbol, amount in plan.buys:
        rank = plan.target.index(symbol) + 1
        _order(
            simulation,
            SimulationOrderSide.BUY,
            stored_symbol[symbol],
            f"Entered the {top} (ranked {rank})",
            amount=quantize(amount, ROUND_DOWN),
        )
    db.flush()
    logger.info(
        "Backtest %d on %s: holding %s; selling %s, buying %s",
        simulation.id,
        day.isoformat(),
        ", ".join(plan.target) or "nothing",
        ", ".join(plan.sells) or "nothing",
        ", ".join(s for s, _ in plan.buys) or "nothing",
    )

    ahead = clock.sessions_to_horizon(db, simulation)
    if not ahead:
        return clock.ride_to_horizon(db, simulation)
    return clock.move(db, simulation, min(rule.rebalance_sessions, len(ahead)))


def _order(
    simulation: Simulation,
    side: SimulationOrderSide,
    symbol: str,
    rationale: str,
    *,
    amount: Decimal | None = None,
    units: Decimal | None = None,
) -> None:
    simulation.orders.append(
        SimulationOrder(
            simulation_id=simulation.id,
            side=side,
            symbol=symbol,
            amount=amount,
            units=units,
            rationale=rationale,
            status=SimulationOrderStatus.PENDING,
            placed_on=simulation.simulation_date,
        )
    )


def mark_failed(db: Session, simulation_id: int, reason: str) -> bool:
    """Record that a running Backtest can't go on: `reveal_failed`, with the
    reason, for good. Returns whether it did."""
    simulation = db.get(Simulation, simulation_id)
    if simulation is None or not simulation.is_backtest:
        return False
    return reveal.mark_step_failed(db, simulation_id, f"The Backtest couldn't run: {reason}")


def running(db: Session) -> list[tuple[int, date]]:
    """Every running Backtest, with the date its next step runs on."""
    return list(
        db.execute(
            select(Simulation.id, Simulation.simulation_date)
            .where(Simulation.status == SimulationStatus.ACTIVE, Simulation.selection_rule_id.is_not(None))
            .order_by(Simulation.id)
        ).tuples()
    )
