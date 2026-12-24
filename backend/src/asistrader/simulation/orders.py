"""A Simulation's choices and clock (#154, ADR 0011): Buys, Sells, advancing.

Every Simulation has a Simulated Portfolio (GLOSSARY.md), created with it
(`create_portfolio`): a Portfolio flagged `simulated`, in the Simulation's
currency, whose one Deposit is the capital, dated the start date. Kept apart
from the user's Portfolios; replayed without Implicit Funding.

**Orders, not instant fills.** A Player places a Buy (an amount in the
Simulation's currency, fee included) or a Sell (units held, as traded on the
Simulation Date) of one instrument on the Simulation Date D. It stays
`pending`, and can be cancelled, until the clock moves past D: then it fills
at the instrument's first open after D (the first session it traded, on or
before the new Simulation Date; until it trades the order waits), so placing
an order reveals nothing after D. A fill is a Transaction of the Simulated
Portfolio dated its session:

  * the price is that session's open as traded then (later Splits undone,
    like the Radar), in the instrument's currency, with that day's carried
    FX rate into the Simulation's (stored on the Transaction);
  * the fee is the Simulation's fee on the fill's value;
  * a Buy gets the whole units its amount buys, fee included, at that price
    (never more than the Cash then: no Implicit Funding); the rest stays
    Cash. One that buys no whole unit is `unfilled`;
  * a Sell's units, given as traded on D, are brought to the fill session's
    basis (times any Split between).

Fills of a step are applied in session order, Sells before Buys within a
session (a day's Sell proceeds pay for its Buys, as the replay settles Cash
per day), then in the order placed.

**Placing.** A Buy must be of an instrument on the Simulation Date's Radar
(it must be stored: `RadarPendingError` until then) and fit in the Cash left
after the pending Buys. A Sell may not exceed the units held net of the
pending Sells (no shorting). An agent must state a Rationale.

**The clock.** `advance` moves the Simulation Date by N Benchmark sessions:
at least `MIN_ADVANCE` (a week), or exactly what is left to the Horizon when
fewer remain, never past the Horizon (the last Benchmark session on or before
start + Horizon). It fills what can fill. Reaching the Horizon sets the
status to `revealing`: no more choices (the Reveal, #155). The route queues
the new date's Radar after the commit. A Simulation can't be abandoned or
deleted.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_DOWN, ROUND_HALF_EVEN, Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from asistrader import market_data
from asistrader.auth.dependencies import Player
from asistrader.market_data.bars import Bar
from asistrader.market_data.fx import FxRateUnavailable
from asistrader.market_data.splits import Split
from asistrader.models.db import (
    Portfolio,
    PortfolioTransaction,
    Simulation,
    SimulationInstrument,
    SimulationOrder,
    SimulationOrderSide,
    SimulationOrderStatus,
    SimulationStatus,
    Ticker,
    TransactionKind,
)
from asistrader.services.portfolio_computation_service import Ledger, replay
from asistrader.simulation import presentation, radar_store
from asistrader.simulation.calendar import horizon_date
from asistrader.simulation.presentation import INSTRUMENT

#: The fewest Benchmark sessions an advance moves (a week), unless fewer are
#: left to the Horizon.
MIN_ADVANCE = 5

_PLACES = Decimal("1e-10")  # the Transactions' Numeric(28, 10)
_ALIAS = re.compile(r"^instrument\s+(\d+)$", re.IGNORECASE)


class ChoiceError(Exception):
    """A choice the Simulation's rules refuse."""


class SimulationNotActiveError(ChoiceError):
    """The Simulation reached its Horizon: no more choices."""


class RadarPendingError(ChoiceError):
    """The Simulation Date's Radar isn't stored yet, so nothing can be
    bought from it."""


class UnknownInstrumentError(ChoiceError):
    pass


class RationaleRequiredError(ChoiceError):
    pass


class InsufficientCashError(ChoiceError):
    pass


class InsufficientUnitsError(ChoiceError):
    pass


class AdvanceError(ChoiceError):
    pass


class OrderNotPendingError(ChoiceError):
    pass


class OrderNotFoundError(Exception):
    pass


# --- The Simulated Portfolio -------------------------------------------------


def create_portfolio(db: Session, simulation: Simulation) -> Portfolio:
    """Give a new Simulation (flushed, so it has an id) its Simulated
    Portfolio: the capital as one Deposit dated the start date. Not
    committed."""
    portfolio = Portfolio(
        user_id=simulation.user_id,
        name=f"Simulation {simulation.id}",
        currency=simulation.currency,
        simulated=True,
    )
    db.add(portfolio)
    db.flush()
    db.add(
        PortfolioTransaction(
            portfolio_id=portfolio.id,
            kind=TransactionKind.DEPOSIT.value,
            date=simulation.start_date,
            amount=simulation.capital,
            fees=0,
        )
    )
    simulation.portfolio_id = portfolio.id
    return portfolio


def split_factor(splits: Sequence[Split], after: date, upto: date | None = None) -> Decimal:
    """The product of the ratios of the Splits effective after `after` and on
    or before `upto` (no end without it): what turns units as traded on
    `after` into units as traded on `upto` (prices divide by it)."""
    factor = Decimal(1)
    for split in splits:
        if split.date > after and (upto is None or split.date <= upto):
            factor *= Decimal(split.ratio)
    return factor


def holdings(db: Session, simulation: Simulation, ledger: Ledger | None = None) -> dict[str, Decimal]:
    """Units held per Symbol on the Simulation Date, as traded that day.
    (The replay's Lots are in the latest Split's basis.)"""
    ledger = ledger or replay(db, simulation.portfolio)
    held = {s: sum((lot.units for lot in ledger.lots[s]), Decimal(0)) for s in ledger.open_tickers()}
    if not held:
        return {}
    events = market_data.splits(db).get_splits(sorted(held))
    return {s: units / split_factor(events.get(s.upper(), ()), simulation.simulation_date) for s, units in held.items()}


def pending_orders(simulation: Simulation) -> list[SimulationOrder]:
    return [o for o in simulation.orders if o.status == SimulationOrderStatus.PENDING.value]


def available_cash(ledger: Ledger, simulation: Simulation) -> Decimal:
    """The Cash the pending Buys leave."""
    reserved = sum(
        (Decimal(o.amount) for o in pending_orders(simulation) if o.side == SimulationOrderSide.BUY.value),
        Decimal(0),
    )
    return Decimal(str(ledger.cash.balance)) - reserved


# --- Placing and cancelling --------------------------------------------------


def locked(db: Session, simulation: Simulation) -> Simulation:
    """`simulation` re-read under a row lock (Postgres), so two steps of one
    Simulation don't interleave."""
    db.execute(select(Simulation.id).where(Simulation.id == simulation.id).with_for_update())
    db.refresh(simulation)
    return simulation


def _ensure_active(simulation: Simulation) -> None:
    if simulation.status is not SimulationStatus.ACTIVE:
        raise SimulationNotActiveError("The Simulation reached its Horizon: no more choices")


def resolve(db: Session, simulation: Simulation, instrument: str) -> str:
    """The Symbol behind a card id: an alias ("Instrument 17") when Blind, a
    Symbol when Named. Raises `UnknownInstrumentError`."""
    if presentation.is_blind(simulation):
        match = _ALIAS.match(instrument.strip())
        symbol = None
        if match:
            symbol = db.scalar(
                select(SimulationInstrument.symbol).where(
                    SimulationInstrument.simulation_id == simulation.id,
                    SimulationInstrument.kind == INSTRUMENT,
                    SimulationInstrument.alias == int(match.group(1)),
                )
            )
    else:
        symbol = db.scalar(select(Ticker.symbol).where(Ticker.symbol == instrument.strip().upper()))
    if symbol is None:
        raise UnknownInstrumentError(f"Unknown instrument: {instrument}")
    return symbol


@dataclass(frozen=True)
class OrderRequest:
    side: SimulationOrderSide
    instrument: str
    amount: Decimal | None = None
    units: Decimal | None = None
    rationale: str | None = None


def place_order(db: Session, player: Player, simulation: Simulation, request: OrderRequest) -> SimulationOrder:
    """Place a Buy or Sell on the Simulation Date, pending until the clock
    moves past it. Committed. Raises a `ChoiceError` for one the rules
    refuse."""
    simulation = locked(db, simulation)
    _ensure_active(simulation)
    rationale = (request.rationale or "").strip() or None
    if rationale is None and player.api_key is not None:
        raise RationaleRequiredError("An agent must state a Rationale for each Buy and Sell")
    symbol = resolve(db, simulation, request.instrument)
    ledger = replay(db, simulation.portfolio)

    if request.side is SimulationOrderSide.BUY:
        if request.amount is None or request.amount <= 0:
            raise ChoiceError("A Buy needs a positive amount")
        radar = radar_store.stored(db, simulation.simulation_date, simulation.currency)
        if radar is None:
            raise RadarPendingError("The Radar of the Simulation Date isn't ready yet")
        if symbol not in radar.instruments:
            raise UnknownInstrumentError(f"{request.instrument} isn't on the Radar of the Simulation Date")
        cash = available_cash(ledger, simulation)
        if request.amount > cash:
            raise InsufficientCashError(
                f"A Buy of {request.amount:,.2f} exceeds the {max(cash, Decimal(0)):,.2f} "
                f"{simulation.currency} of Cash left after the pending Buys"
            )
    else:
        if request.units is None or request.units <= 0:
            raise ChoiceError("A Sell needs positive units")
        held = holdings(db, simulation, ledger).get(symbol, Decimal(0))
        selling = sum(
            (
                Decimal(o.units)
                for o in pending_orders(simulation)
                if o.side == SimulationOrderSide.SELL.value and o.symbol == symbol
            ),
            Decimal(0),
        )
        free = held - selling
        if request.units > free:
            raise InsufficientUnitsError(
                f"A Sell of {request.units.normalize():f} exceeds the "
                f"{max(free, Decimal(0)).normalize():f} units held net of the pending Sells"
            )

    order = SimulationOrder(
        simulation_id=simulation.id,
        side=request.side.value,
        symbol=symbol,
        amount=request.amount if request.side is SimulationOrderSide.BUY else None,
        units=request.units if request.side is SimulationOrderSide.SELL else None,
        rationale=rationale,
        status=SimulationOrderStatus.PENDING.value,
        placed_on=simulation.simulation_date,
    )
    db.add(order)
    db.commit()
    db.refresh(order)
    return order


def get_order(simulation: Simulation, order_id: int) -> SimulationOrder:
    for order in simulation.orders:
        if order.id == order_id:
            return order
    raise OrderNotFoundError(f"Order {order_id} not found")


def cancel_order(db: Session, simulation: Simulation, order_id: int) -> SimulationOrder:
    """Cancel a pending order (before the clock moves past it). Committed."""
    simulation = locked(db, simulation)
    order = get_order(simulation, order_id)
    if order.status != SimulationOrderStatus.PENDING.value:
        raise OrderNotPendingError(f"Order {order_id} is {order.status}, not pending")
    order.status = SimulationOrderStatus.CANCELLED.value
    db.commit()
    db.refresh(order)
    return order


# --- Filling -----------------------------------------------------------------


def _q(value: Decimal) -> Decimal:
    return value.quantize(_PLACES, rounding=ROUND_HALF_EVEN)


def _first_open(bars: Sequence[Bar], after: date) -> Bar | None:
    for bar in bars:
        if bar.date > after and bar.open is not None and bar.open > 0:
            return bar
    return None


def _fill(db: Session, simulation: Simulation, until: date) -> None:
    """Fill every pending order that can by `until` (the new Simulation
    Date): at its instrument's first open after the day it was placed on.
    Nothing after `until` is read. Not committed."""
    pending = pending_orders(simulation)
    if not pending:
        return
    symbols = sorted({o.symbol for o in pending})
    first_day = min(o.placed_on for o in pending) + timedelta(days=1)
    bars = market_data.bars(db).get_bars(symbols, start=first_day, end=until)
    events = market_data.splits(db).get_splits(symbols)
    currency_of: Mapping[str, str | None] = dict(
        db.execute(select(Ticker.symbol, Ticker.currency).where(Ticker.symbol.in_(symbols))).all()
    )

    due: list[tuple[date, int, int, SimulationOrder, Bar]] = []
    for order in pending:
        bar = _first_open(bars[order.symbol.upper()], order.placed_on)
        if bar is not None and currency_of.get(order.symbol):
            side = 0 if order.side == SimulationOrderSide.SELL.value else 1
            due.append((bar.date, side, order.id, order, bar))
    if not due:
        return
    due.sort(key=lambda d: d[:3])
    table = market_data.fx(db).rate_table(
        sorted({simulation.currency, *(currency_of[o.symbol] for *_, o, _ in due)}),
        due[0][0],
        due[-1][0],
    )

    ledger = replay(db, simulation.portfolio)
    cash = Decimal(str(ledger.cash.balance))
    fee = Decimal(simulation.fee)
    for day, _, _, order, bar in due:
        ccy = currency_of[order.symbol]
        splits = events.get(order.symbol.upper(), ())
        try:
            fx = _q(Decimal(str(table.carried_factor(ccy, simulation.currency, day))))
        except FxRateUnavailable:
            continue  # stays pending until a rate is stored
        price = _q(Decimal(str(bar.open)) * split_factor(splits, day))
        if order.side == SimulationOrderSide.BUY.value:
            unit_cost = price * (1 + fee) * fx
            wanted = (Decimal(order.amount) / unit_cost).to_integral_value(rounding=ROUND_DOWN)
            units = min(wanted, (max(cash, Decimal(0)) / unit_cost).to_integral_value(rounding=ROUND_DOWN))
            if units <= 0:
                order.status = SimulationOrderStatus.UNFILLED.value
                order.filled_on = day
                order.note = (
                    "The amount buys no whole unit at the fill price"
                    if wanted <= 0
                    else "No Cash left to buy a whole unit at the fill price"
                )
                continue
            if units < wanted:
                order.note = "Reduced to the units the Cash left could buy"
            fees = _q(units * price * fee)
            cash -= (units * price + fees) * fx
            kind = TransactionKind.BUY
        else:
            units = _q(Decimal(order.units) * split_factor(splits, order.placed_on, day))
            fees = _q(units * price * fee)
            cash += (units * price - fees) * fx
            kind = TransactionKind.SELL
        transaction = PortfolioTransaction(
            portfolio_id=simulation.portfolio_id,
            kind=kind.value,
            date=day,
            ticker=order.symbol,
            units=units,
            price=price,
            fees=fees,
            fx_rate=fx,
        )
        db.add(transaction)
        db.flush()
        order.transaction_id = transaction.id
        order.status = SimulationOrderStatus.FILLED.value
        order.filled_on = day
    db.flush()
    # The Portfolio's own rules, checked as for any write: no oversell, and
    # no Buy beyond the Cash (a Simulated Portfolio has no Implicit Funding).
    replay(db, simulation.portfolio)


# --- The clock ---------------------------------------------------------------


def sessions_to_horizon(db: Session, simulation: Simulation) -> tuple[date, ...]:
    """The Benchmark's sessions after the Simulation Date, up to the Horizon
    (start + Horizon): the dates the clock can move to. Only the dates are
    read."""
    end = horizon_date(simulation.start_date, simulation.horizon_months)
    start = simulation.simulation_date + timedelta(days=1)
    if start > end:
        return ()
    return market_data.bars(db).get_closes([simulation.benchmark], start=start, end=end)[
        simulation.benchmark.upper()
    ].dates


def advance(db: Session, simulation: Simulation, sessions: int) -> Simulation:
    """Move the Simulation Date `sessions` Benchmark sessions forward, filling
    the pending orders that can fill by then; at the Horizon the Simulation
    becomes `revealing`. Committed. Raises `AdvanceError` for fewer than
    `MIN_ADVANCE` sessions (unless that is all that is left) or past the
    Horizon."""
    simulation = locked(db, simulation)
    _ensure_active(simulation)
    ahead = sessions_to_horizon(db, simulation)
    if sessions > len(ahead):
        raise AdvanceError(f"Only {len(ahead)} sessions are left to the Horizon")
    if sessions < MIN_ADVANCE and sessions != len(ahead):
        raise AdvanceError(
            f"The clock moves at least {MIN_ADVANCE} sessions at a time "
            f"(or all of them when fewer are left to the Horizon)"
        )
    new_date = ahead[sessions - 1]
    try:
        _fill(db, simulation, new_date)
    except Exception:
        db.rollback()
        raise
    simulation.simulation_date = new_date
    if sessions == len(ahead):
        simulation.status = SimulationStatus.REVEALING
    db.commit()
    db.refresh(simulation)
    return simulation
