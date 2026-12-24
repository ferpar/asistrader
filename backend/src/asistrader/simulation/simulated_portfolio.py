"""A Simulation's Simulated Portfolio (GLOSSARY.md, #154): created with the
Simulation, and its money.

A Portfolio flagged `simulated`, in the Simulation's currency, whose one
Deposit is the capital, dated the start date. Kept apart from the user's
Portfolios; replayed without Implicit Funding. Its Buys and Sells are the
Simulation's filled orders (`orders`), each a Transaction carrying its
price, fee and FX rate, so their money is computed here in `Decimal`, one
way for filling and for showing.
"""

from __future__ import annotations

from decimal import ROUND_HALF_EVEN, Decimal

from sqlalchemy.orm import Session

from asistrader import market_data
from asistrader.models.db import (
    Portfolio,
    PortfolioTransaction,
    Simulation,
    SimulationOrder,
    SimulationOrderSide,
    SimulationOrderStatus,
    TransactionKind,
)
from asistrader.services.portfolio_computation_service import Ledger, replay, transactions_of
from asistrader.simulation.split_basis import split_factor

#: The Transactions' Numeric(28, 10).
PLACES = Decimal("1e-10")


def quantize(value: Decimal, rounding: str = ROUND_HALF_EVEN) -> Decimal:
    return value.quantize(PLACES, rounding=rounding)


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


# --- Money -------------------------------------------------------------------


def fee_of(units: Decimal, price: Decimal, rate: Decimal) -> Decimal:
    """The fee on a fill: `rate` of its value, in the instrument's currency."""
    return quantize(units * price * rate)


def fill_money(kind: TransactionKind, units: Decimal, price: Decimal, fees: Decimal, fx: Decimal) -> Decimal:
    """What a fill moves, in the Simulation's currency: a Buy's cost, fee
    included; a Sell's proceeds, net of the fee."""
    if kind is TransactionKind.BUY:
        return (units * price + fees) * fx
    return (units * price - fees) * fx


def transaction_fx(tx: PortfolioTransaction) -> Decimal:
    """The FX rate a Buy or Sell filled at into the Simulation's currency
    (1 when none is recorded: the instrument is in that currency)."""
    return Decimal(tx.fx_rate) if tx.fx_rate is not None else Decimal(1)


def transaction_money(tx: PortfolioTransaction) -> Decimal:
    """The money a Transaction moved (`fill_money` for a Buy or Sell, the
    amount of a Deposit or Withdrawal)."""
    kind = TransactionKind(tx.kind)
    if kind.moves_money:
        return Decimal(tx.amount)
    return fill_money(kind, Decimal(tx.units), Decimal(tx.price), Decimal(tx.fees or 0), transaction_fx(tx))


def cash(db: Session, simulation: Simulation) -> Decimal:
    """The Simulated Portfolio's Cash: the capital, less the Buys' costs,
    plus the Sells' proceeds."""
    sign = {TransactionKind.DEPOSIT: 1, TransactionKind.SELL: 1, TransactionKind.BUY: -1, TransactionKind.WITHDRAWAL: -1}
    return sum(
        (sign[TransactionKind(tx.kind)] * transaction_money(tx) for tx in transactions_of(db, simulation.portfolio_id)),
        Decimal(0),
    )


def pending_orders(simulation: Simulation) -> list[SimulationOrder]:
    return [o for o in simulation.orders if o.status is SimulationOrderStatus.PENDING]


def reserved(simulation: Simulation) -> Decimal:
    """The Cash the pending Buys hold."""
    return sum(
        (Decimal(o.amount) for o in pending_orders(simulation) if o.side is SimulationOrderSide.BUY),
        Decimal(0),
    )


def holdings(db: Session, simulation: Simulation, ledger: Ledger | None = None) -> dict[str, Decimal]:
    """Units held per Symbol on the Simulation Date, as traded that day.
    (The replay's Lots are in the latest Split's basis.)"""
    ledger = ledger or replay(db, simulation.portfolio)
    held = {s: sum((lot.units for lot in ledger.lots[s]), Decimal(0)) for s in ledger.open_tickers()}
    if not held:
        return {}
    events = market_data.splits(db).get_splits(sorted(held))
    return {s: units / split_factor(events.get(s.upper(), ()), simulation.simulation_date) for s, units in held.items()}
