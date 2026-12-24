"""A Simulation's orders (#154, ADR 0011): placing, cancelling, filling.

**Orders, not instant fills.** A Player places a Buy or a Sell of one
instrument on the Simulation Date D. It stays `pending`, and can be
cancelled, until the clock moves past D (`clock.advance`, which calls
`fill_pending`); so placing one reveals nothing after D.

  * A Buy is an amount in the Simulation's currency, fee included, of an
    instrument on D's stored Radar (`RadarPendingError` until it is stored),
    within the Cash the pending Buys leave.
  * A Sell may not exceed the units held net of the pending Sells (no
    shorting): units as traded on D when Named, a fraction (0 < f ≤ 1) of
    the holding when Blind.
  * An agent (an API key) must state a Rationale.

Refusals don't tell an unknown instrument from one not on the Radar (or not
held).

**Filling.** When the clock moves past D, every pending order is closed: it
fills at its instrument's next session after D (its first bar, on or before
the new Simulation Date), or is `unfilled` with the reason (generic when
Blind) when it can't fill there: no such session or open, no FX rate, no
known currency, no Cash. Never later, against another day's Cash. A fill is
a Transaction of the Simulated Portfolio dated its session:

  * the price is that session's open as traded then (later Splits undone,
    like the Radar), in the instrument's currency, with that day's carried
    FX rate into the Simulation's (stored on the Transaction);
  * the fee is the Simulation's fee on the fill's value;
  * a Buy gets what its amount buys, fee included, never more than the
    Cash then (no Implicit Funding): whole units when Named (the rest stays
    Cash), fractional units when Blind (so the Cash left doesn't bound the
    price level) and in a Backtest (#159: no human Player, and it is
    compared with baselines bought in fractional units);
  * a Sell's units, as traded on D, are brought to the fill session's basis.

Fills are applied in session order, Sells before Buys within a session (a
day's Sell proceeds pay for its Buys, as the replay settles Cash per day),
then in the order placed.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_DOWN, Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from asistrader import market_data
from asistrader.auth.dependencies import Player
from asistrader.market_data.bars import Bar
from asistrader.market_data.fx import FxRateUnavailable
from asistrader.models.db import (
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
from asistrader.services.portfolio_computation_service import replay
from asistrader.simulation import presentation, radar_store
from asistrader.simulation.presentation import INSTRUMENT
from asistrader.simulation.simulated_portfolio import (
    cash,
    fee_of,
    fill_money,
    holdings,
    pending_orders,
    quantize,
    reserved,
)
from asistrader.simulation.engine.total_return import settlement_key
from asistrader.simulation.split_basis import split_factor

_ALIAS = re.compile(r"^instrument\s+(\d+)$", re.IGNORECASE)

#: Why an order didn't fill, as a Blind Simulation says it.
BLIND_UNFILLED = "Couldn't be filled at the instrument's next session"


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


class OrderNotPendingError(ChoiceError):
    pass


class OrderNotFoundError(Exception):
    pass


class BacktestChoiceError(ChoiceError):
    """A Backtest's choices are its Selection Rule's (#159): nobody else
    places, cancels or advances them."""


def ensure_player_choices(simulation: Simulation) -> None:
    """Refuse a choice made by hand in a Backtest."""
    if simulation.is_backtest:
        raise BacktestChoiceError("A Backtest's choices are its Selection Rule's")


def locked(db: Session, simulation: Simulation) -> Simulation:
    """`simulation` re-read under a row lock (Postgres), so two steps of one
    Simulation don't interleave."""
    db.execute(select(Simulation.id).where(Simulation.id == simulation.id).with_for_update())
    db.refresh(simulation)
    return simulation


def ensure_active(simulation: Simulation) -> None:
    if simulation.status is not SimulationStatus.ACTIVE:
        raise SimulationNotActiveError("The Simulation reached its Horizon: no more choices")


def _symbol(db: Session, simulation: Simulation, instrument: str) -> str | None:
    """The Symbol behind a card id (an alias when Blind), or None."""
    if not presentation.is_blind(simulation):
        return instrument.strip().upper()
    match = _ALIAS.match(instrument.strip())
    if not match:
        return None
    return db.scalar(
        select(SimulationInstrument.symbol).where(
            SimulationInstrument.simulation_id == simulation.id,
            SimulationInstrument.kind == INSTRUMENT,
            SimulationInstrument.alias == int(match.group(1)),
        )
    )


# --- Placing and cancelling --------------------------------------------------


@dataclass(frozen=True)
class OrderRequest:
    side: SimulationOrderSide
    instrument: str
    amount: Decimal | None = None
    units: Decimal | None = None
    fraction: Decimal | None = None
    rationale: str | None = None


def place_order(db: Session, player: Player, simulation: Simulation, request: OrderRequest) -> SimulationOrder:
    """Place a Buy or Sell on the Simulation Date, pending until the clock
    moves past it. Committed. Raises a `ChoiceError` for one the rules
    refuse."""
    ensure_player_choices(simulation)
    simulation = locked(db, simulation)
    ensure_active(simulation)
    rationale = (request.rationale or "").strip() or None
    if rationale is None and player.api_key is not None:
        raise RationaleRequiredError("An agent must state a Rationale for each Buy and Sell")
    symbol = _symbol(db, simulation, request.instrument)
    units: Decimal | None = None
    if request.side is SimulationOrderSide.BUY:
        if request.amount is None or request.amount <= 0:
            raise ChoiceError("A Buy needs a positive amount")
        radar = radar_store.stored(db, simulation.simulation_date, simulation.currency)
        if radar is None:
            raise RadarPendingError("The Radar of the Simulation Date isn't ready yet")
        if symbol is None or symbol not in radar.instruments:
            raise UnknownInstrumentError(f"{request.instrument} isn't on the Radar of the Simulation Date")
        left = cash(db, simulation) - reserved(simulation)
        if request.amount > left:
            raise InsufficientCashError(
                f"A Buy of {request.amount:,.2f} exceeds the {max(left, Decimal(0)):,.2f} "
                f"{simulation.currency} of Cash left after the pending Buys"
            )
    else:
        units = _sell_units(db, simulation, symbol, request)
    order = SimulationOrder(
        simulation_id=simulation.id,
        side=request.side,
        symbol=symbol,
        amount=request.amount if request.side is SimulationOrderSide.BUY else None,
        units=units,
        fraction=request.fraction if request.side is SimulationOrderSide.SELL else None,
        rationale=rationale,
        status=SimulationOrderStatus.PENDING,
        placed_on=simulation.simulation_date,
    )
    db.add(order)
    db.commit()
    db.refresh(order)
    return order


def _sell_units(db: Session, simulation: Simulation, symbol: str | None, request: OrderRequest) -> Decimal:
    """A Sell's units as traded on the Simulation Date: given when Named, the
    fraction of the holding when Blind; within the units held net of the
    pending Sells."""
    blind = presentation.is_blind(simulation)
    if blind and (request.fraction is None or request.units is not None):
        raise ChoiceError("A Blind Simulation sells a fraction (0 to 1) of a holding")
    if not blind and (request.units is None or request.fraction is not None):
        raise ChoiceError("A Named Simulation sells units")
    held = holdings(db, simulation).get(symbol, Decimal(0)) if symbol is not None else Decimal(0)
    if held <= 0:
        raise InsufficientUnitsError(f"Nothing of {request.instrument} is held")
    if blind:
        if not 0 < request.fraction <= 1:
            raise ChoiceError("A Sell's fraction is more than 0 and at most 1")
        units = quantize(request.fraction * held, ROUND_DOWN)
    else:
        units = request.units
        if units <= 0:
            raise ChoiceError("A Sell needs positive units")
    selling = sum(
        (Decimal(o.units) for o in pending_orders(simulation) if o.side is SimulationOrderSide.SELL and o.symbol == symbol),
        Decimal(0),
    )
    if units > held - selling:
        if blind:
            raise InsufficientUnitsError("The pending Sells already sell that part of the holding")
        raise InsufficientUnitsError(
            f"A Sell of {units.normalize():f} exceeds the "
            f"{max(held - selling, Decimal(0)).normalize():f} units held net of the pending Sells"
        )
    return units


def get_order(simulation: Simulation, order_id: int) -> SimulationOrder:
    for order in simulation.orders:
        if order.id == order_id:
            return order
    raise OrderNotFoundError(f"Order {order_id} not found")


def cancel_order(db: Session, simulation: Simulation, order_id: int) -> SimulationOrder:
    """Cancel a pending order (before the clock moves past it). Committed."""
    ensure_player_choices(simulation)
    simulation = locked(db, simulation)
    ensure_active(simulation)
    order = get_order(simulation, order_id)
    if order.status is not SimulationOrderStatus.PENDING:
        raise OrderNotPendingError(f"Order {order_id} is {order.status.value}, not pending")
    order.status = SimulationOrderStatus.CANCELLED
    db.commit()
    db.refresh(order)
    return order


# --- Filling -----------------------------------------------------------------


def _unfilled(simulation: Simulation, order: SimulationOrder, reason: str) -> None:
    order.status = SimulationOrderStatus.UNFILLED
    order.note = BLIND_UNFILLED if presentation.is_blind(simulation) else reason


def _usable(bar: Bar) -> bool:
    return bar.open is not None and bar.open > 0


def fill_pending(db: Session, simulation: Simulation, until: date) -> None:
    """Close every pending order as the clock moves to `until` (the new
    Simulation Date): filled at its instrument's next session after the day
    it was placed on, or `unfilled`. Nothing after `until` is read. Not
    committed."""
    pending = pending_orders(simulation)
    if not pending:
        return
    blind = presentation.is_blind(simulation)
    # Fractional units when Blind (no price level leaks) and in a Backtest
    # (no human Player: it buys like the baselines it is compared with).
    fractional = blind or simulation.is_backtest
    symbols = sorted({o.symbol for o in pending})
    first_day = min(o.placed_on for o in pending) + timedelta(days=1)
    bars = market_data.bars(db).get_bars(symbols, start=first_day, end=until)
    events = market_data.splits(db).get_splits(symbols)
    currency_of: Mapping[str, str | None] = dict(
        db.execute(select(Ticker.symbol, Ticker.currency).where(Ticker.symbol.in_(symbols))).all()
    )

    due: list[tuple[tuple, SimulationOrder, Bar]] = []
    for order in pending:
        session = next((b for b in bars[order.symbol.upper()] if b.date > order.placed_on), None)
        if not currency_of.get(order.symbol):
            _unfilled(simulation, order, f"{order.symbol}'s currency is unknown")
        elif session is None:
            _unfilled(simulation, order, f"{order.symbol} didn't trade by the new Simulation Date")
        elif not _usable(session):
            order.filled_on = session.date
            _unfilled(simulation, order, f"{order.symbol} has no opening price on its next session")
        else:
            is_sell = order.side is SimulationOrderSide.SELL
            due.append((settlement_key(session.date, is_sell, order.id), order, session))
    if not due:
        return
    due.sort(key=lambda d: d[0])
    table = market_data.fx(db).rate_table(
        sorted({simulation.currency, *(currency_of[o.symbol] for _, o, _ in due)}), due[0][2].date, due[-1][2].date
    )

    left = cash(db, simulation)
    fee = Decimal(simulation.fee)
    for _, order, session in due:
        day = session.date
        order.filled_on = day
        ccy = currency_of[order.symbol]
        splits = events.get(order.symbol.upper(), ())
        try:
            fx = quantize(Decimal(str(table.carried_factor(ccy, simulation.currency, day))))
        except FxRateUnavailable:
            _unfilled(simulation, order, f"No {ccy} FX rate on its next session")
            continue
        price = quantize(Decimal(str(session.open)) * split_factor(splits, day))
        if order.side is SimulationOrderSide.BUY:
            kind = TransactionKind.BUY
            unit_cost = price * (1 + fee) * fx
            budget = min(Decimal(order.amount), max(left, Decimal(0)))
            if fractional:
                units = quantize(budget / unit_cost, ROUND_DOWN)
            else:
                units = (budget / unit_cost).to_integral_value(rounding=ROUND_DOWN)
            if units <= 0:
                _unfilled(
                    simulation,
                    order,
                    "No Cash left" if budget <= 0 else "The amount buys no whole unit at the fill price",
                )
                continue
            if budget < Decimal(order.amount):
                order.note = "Reduced to what the Cash left could buy"
        else:
            kind = TransactionKind.SELL
            units = quantize(Decimal(order.units) * split_factor(splits, order.placed_on, day))
        fees = fee_of(units, price, fee)
        money = fill_money(kind, units, price, fees, fx)
        left += -money if kind is TransactionKind.BUY else money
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
        order.status = SimulationOrderStatus.FILLED
    db.flush()
    # The Portfolio's own rules, checked as for any write: no oversell, and
    # no Buy beyond the Cash (a Simulated Portfolio has no Implicit Funding).
    replay(db, simulation.portfolio)
