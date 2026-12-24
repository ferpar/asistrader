"""What a Simulation shows of its Simulated Portfolio (#154): its Holdings,
Cash, Total Value and Performance Index, its orders and its Transactions, as
of the Simulation Date and as its Player sees the Radar.

Measured by the Portfolio code (`compute_summary`, `compute_history`) as of
the Simulation Date, so nothing after it is read. Money is in the
Simulation's currency. Units and unit prices are as traded: a Holding's on
the Simulation Date, a fill's on its session (the replay keeps Lots in the
latest Split's basis; this undoes the later Splits, like the Radar).

  * **Named**: Symbols, names and dates.
  * **Blind**: aliases, unit prices rebased like the Radar's (times the
    instrument's scale on the day they were traded), no names, no dates:
    every day is a count of Benchmark sessions since the start.

Amounts in the Simulation's currency are shown in both modes. (A Holding's
value over its units is its price in that currency: Blind hides price
levels from the Radar, not from a Player's own fills.)
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from asistrader import market_data
from asistrader.market_data.splits import Split
from asistrader.models.db import (
    PortfolioTransaction,
    Simulation,
    SimulationInstrument,
    SimulationOrder,
    SimulationOrderSide,
    Ticker,
    TransactionKind,
)
from asistrader.models.schemas import (
    SimulationFillSchema,
    SimulationHoldingSchema,
    SimulationOrderSchema,
    SimulationPortfolioResponse,
    SimulationTransactionSchema,
)
from asistrader.services.portfolio_computation_service import compute_summary, transactions_of
from asistrader.services.portfolio_history_service import compute_history
from asistrader.simulation import orders as choices
from asistrader.simulation import presentation
from asistrader.simulation.presentation import INSTRUMENT


@dataclass(frozen=True)
class _View:
    """How one Simulation shows instruments, prices and days."""

    simulation: Simulation
    sessions: tuple[date, ...]  # the Benchmark's, from the start to the Simulation Date
    rows: Mapping[str, SimulationInstrument]  # Blind: alias and base per Symbol
    splits: Mapping[str, tuple[Split, ...]]
    names: Mapping[str, str | None]

    @property
    def blind(self) -> bool:
        return presentation.is_blind(self.simulation)

    def session(self, day: date) -> int:
        """Benchmark sessions from the start to `day`."""
        return bisect_right(self.sessions, day) - bisect_right(self.sessions, self.simulation.start_date)

    def date(self, day: date | None) -> date | None:
        return None if self.blind else day

    def label(self, symbol: str) -> str:
        if not self.blind:
            return symbol
        row = self.rows.get(symbol)
        return presentation.instrument_alias(row.alias) if row and row.alias is not None else "Instrument"

    def price(self, symbol: str, price: float | None, day: date) -> float | None:
        """A unit price as traded on `day` (in the Simulation's currency) as
        shown: rebased when Blind."""
        if price is None or not self.blind:
            return price
        row = self.rows.get(symbol)
        if row is None:
            return None
        scale = presentation.scale_on(row.base, row.base_day, day, self.splits.get(symbol.upper(), ()))
        return None if scale is None else price * scale


def _view(db: Session, simulation: Simulation, symbols: Iterable[str]) -> _View:
    symbols = sorted(set(symbols))
    sessions = market_data.bars(db).get_closes(
        [simulation.benchmark], start=simulation.start_date, end=simulation.simulation_date
    )[simulation.benchmark.upper()].dates
    splits = market_data.splits(db).get_splits(symbols) if symbols else {}
    rows: dict[str, SimulationInstrument] = {}
    names: dict[str, str | None] = {}
    if presentation.is_blind(simulation):
        rows = {
            r.symbol: r
            for r in db.scalars(
                select(SimulationInstrument).where(
                    SimulationInstrument.simulation_id == simulation.id,
                    SimulationInstrument.kind == INSTRUMENT,
                )
            )
        }
    elif symbols:
        names = dict(db.execute(select(Ticker.symbol, Ticker.name).where(Ticker.symbol.in_(symbols))).all())
    return _View(simulation, tuple(sessions), rows, splits, names)


def _fill_figures(tx: PortfolioTransaction) -> tuple[float, float, float, float]:
    """A Buy's or Sell's units, unit price, fees and money moved (cost, fee
    included; proceeds, net of it), in the Simulation's currency."""
    fx = Decimal(tx.fx_rate) if tx.fx_rate is not None else Decimal(1)
    units, price, fees = Decimal(tx.units), Decimal(tx.price), Decimal(tx.fees or 0)
    if tx.kind == TransactionKind.BUY.value:
        total = (units * price + fees) * fx
    else:
        total = (units * price - fees) * fx
    return float(units), float(price * fx), float(fees * fx), float(total)


def _order(view: _View, order: SimulationOrder) -> SimulationOrderSchema:
    fill = None
    tx = order.transaction
    if tx is not None:
        units, price, fees, total = _fill_figures(tx)
        fill = SimulationFillSchema(
            session=view.session(tx.date),
            date=view.date(tx.date),
            units=units,
            price=view.price(order.symbol, price, tx.date),
            fees=fees,
            total=total,
        )
    return SimulationOrderSchema(
        id=order.id,
        side=order.side,
        instrument=view.label(order.symbol),
        amount=None if order.amount is None else float(order.amount),
        units=None if order.units is None else float(order.units),
        rationale=order.rationale,
        status=order.status,
        placed_session=view.session(order.placed_on),
        placed_date=view.date(order.placed_on),
        fill=fill,
        note=order.note,
    )


def order_views(db: Session, simulation: Simulation, orders: list[SimulationOrder]) -> list[SimulationOrderSchema]:
    view = _view(db, simulation, (o.symbol for o in orders))
    return [_order(view, o) for o in orders]


def transaction_views(db: Session, simulation: Simulation) -> list[SimulationTransactionSchema]:
    """The Simulated Portfolio's Transactions in replay order, each Buy and
    Sell with its order's Rationale."""
    transactions = transactions_of(db, simulation.portfolio_id)
    by_transaction = {o.transaction_id: o for o in simulation.orders if o.transaction_id is not None}
    view = _view(db, simulation, (tx.ticker for tx in transactions if tx.ticker))
    out = []
    for tx in transactions:
        order = by_transaction.get(tx.id)
        if tx.kind in (TransactionKind.BUY.value, TransactionKind.SELL.value):
            units, price, fees, total = _fill_figures(tx)
            instrument, shown_price = view.label(tx.ticker), view.price(tx.ticker, price, tx.date)
        else:
            units = price = fees = shown_price = instrument = None
            total = float(tx.amount)
        out.append(
            SimulationTransactionSchema(
                id=tx.id,
                kind=tx.kind,
                session=view.session(tx.date),
                date=view.date(tx.date),
                instrument=instrument,
                units=units,
                price=shown_price,
                fees=fees,
                amount=total,
                rationale=order.rationale if order is not None else None,
                order_id=order.id if order is not None else None,
            )
        )
    return out


def portfolio_view(db: Session, simulation: Simulation) -> SimulationPortfolioResponse:
    """The Simulated Portfolio as of the Simulation Date."""
    day = simulation.simulation_date
    portfolio = simulation.portfolio
    summary = compute_summary(db, portfolio, as_of=day)
    history = compute_history(db, portfolio, end=day)
    pending = choices.pending_orders(simulation)
    view = _view(db, simulation, [*(h.ticker for h in summary.holdings), *(o.symbol for o in pending)])

    holdings = []
    for h in summary.holdings:
        units = float(Decimal(str(h.units)) / choices.split_factor(view.splits.get(h.ticker.upper(), ()), day))
        holdings.append(
            SimulationHoldingSchema(
                instrument=view.label(h.ticker),
                symbol=None if view.blind else h.ticker,
                name=None if view.blind else view.names.get(h.ticker),
                units=units,
                price=view.price(h.ticker, h.value / units if units else None, day),
                price_date=view.date(h.last_price_date),
                cost=h.cost,
                value=h.value,
                weight=h.weight,
                unrealized_gain=h.unrealized_gain,
                unrealized_gain_pct=h.unrealized_gain_pct,
            )
        )
    holdings.sort(key=lambda h: (-h.value, h.instrument))
    reserved = sum(float(o.amount) for o in pending if o.side == SimulationOrderSide.BUY.value)
    capital = float(simulation.capital)
    return SimulationPortfolioResponse(
        simulation_id=simulation.id,
        sessions_elapsed=view.session(day),
        date=view.date(day),
        currency=simulation.currency,
        capital=capital,
        cash=summary.cash,
        available_cash=summary.cash - reserved,
        invested=summary.invested,
        portfolio_value=summary.portfolio_value,
        total_value=summary.total_value,
        total_return_pct=summary.total_value / capital - 1 if capital else 0.0,
        unrealized_gain=summary.unrealized_gain,
        unrealized_gain_pct=summary.unrealized_gain_pct,
        realized_gain=summary.realized_gain,
        total_gain=summary.total_gain,
        performance_index=history.performance_index[-1] if history.performance_index else 100.0,
        holdings=holdings,
        pending_orders=[_order(view, o) for o in pending],
    )
