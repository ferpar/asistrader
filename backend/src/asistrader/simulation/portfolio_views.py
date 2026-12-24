"""What a Simulation shows of its Simulated Portfolio (#154): its Holdings,
Cash, Total Value and Performance Index, its orders and its Transactions, as
of the Simulation Date and as its Player sees the Radar.

Measured by the Portfolio code (`compute_summary`, `compute_history`) as of
the Simulation Date, so nothing after it is read. Money is in the
Simulation's currency. Units and unit prices are as traded: a Holding's on
the Simulation Date, a fill's on its session (the replay keeps Lots in the
latest Split's basis; this undoes the later Splits, like the Radar).

  * **Named**: Symbols, names and dates.
  * **Blind**: aliases, no names, no dates (every day is a count of
    Benchmark sessions since the start), and no price level: unit prices
    are rebased like the Radar's (times the instrument's scale on the day
    they were traded) and units are on that rebased basis (divided by the
    scale), so units × price is still the money, which is shown in the
    Simulation's currency. Blind Buys fill fractional units, so neither
    units nor the Cash left bound a real price.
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
    Ticker,
    TransactionKind,
)
from asistrader.models.schemas import (
    SimulationFillSchema,
    SimulationHoldingSchema,
    SimulationOrderSchema,
    SimulationPerformancePointSchema,
    SimulationPerformanceResponse,
    SimulationPortfolioResponse,
    SimulationTransactionSchema,
)
from asistrader.services.portfolio_computation_service import compute_summary, transactions_of
from asistrader.services.portfolio_history_service import compute_history
from asistrader.simulation import presentation
from asistrader.simulation.calendar import benchmark_sessions
from asistrader.simulation.presentation import INSTRUMENT
from asistrader.simulation.simulated_portfolio import (
    cash,
    pending_orders,
    reserved,
    transaction_fx,
    transaction_money,
)
from asistrader.simulation.split_basis import split_factor


@dataclass(frozen=True)
class _View:
    """How one Simulation shows instruments, units, prices and days."""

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

    def _scale(self, symbol: str, day: date) -> float | None:
        row = self.rows.get(symbol)
        if row is None:
            return None
        return presentation.scale_on(row.base, row.base_day, day, self.splits.get(symbol.upper(), ()))

    def price(self, symbol: str, price: float | None, day: date) -> float | None:
        """A unit price as traded on `day` (in the Simulation's currency) as
        shown: rebased when Blind."""
        if price is None or not self.blind:
            return price
        scale = self._scale(symbol, day)
        return None if scale is None else price * scale

    def units(self, symbol: str, units: float, day: date) -> float | None:
        """Units as traded on `day` as shown: on the rebased basis when Blind
        (so shown units × shown price is the money)."""
        if not self.blind:
            return units
        scale = self._scale(symbol, day)
        return None if not scale else units / scale


def _view(db: Session, simulation: Simulation, symbols: Iterable[str]) -> _View:
    symbols = sorted(set(symbols))
    sessions = benchmark_sessions(
        market_data.bars(db), simulation.benchmark, simulation.start_date, simulation.simulation_date
    )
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


@dataclass(frozen=True)
class _Fill:
    """A Buy's or Sell's figures as shown: units, unit price (in the
    Simulation's currency), fees and money moved."""

    units: float | None
    price: float | None
    fees: float
    total: float


def _fill(view: _View, tx: PortfolioTransaction) -> _Fill:
    fx = transaction_fx(tx)
    return _Fill(
        units=view.units(tx.ticker, float(tx.units), tx.date),
        price=view.price(tx.ticker, float(Decimal(tx.price) * fx), tx.date),
        fees=float(Decimal(tx.fees or 0) * fx),
        total=float(transaction_money(tx)),
    )


def _order(view: _View, order: SimulationOrder) -> SimulationOrderSchema:
    fill = None
    tx = order.transaction
    if tx is not None:
        figures = _fill(view, tx)
        fill = SimulationFillSchema(
            session=view.session(tx.date),
            date=view.date(tx.date),
            units=figures.units,
            price=figures.price,
            fees=figures.fees,
            total=figures.total,
        )
    return SimulationOrderSchema(
        id=order.id,
        side=order.side.value,
        instrument=view.label(order.symbol),
        amount=None if order.amount is None else float(order.amount),
        units=None if order.units is None or view.blind else float(order.units),
        fraction=None if order.fraction is None else float(order.fraction),
        rationale=order.rationale,
        status=order.status.value,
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
        instrument = units = price = fees = None
        if not TransactionKind(tx.kind).moves_money:
            figures = _fill(view, tx)
            instrument, units, price, fees = view.label(tx.ticker), figures.units, figures.price, figures.fees
        out.append(
            SimulationTransactionSchema(
                id=tx.id,
                kind=tx.kind,
                session=view.session(tx.date),
                date=view.date(tx.date),
                instrument=instrument,
                units=units,
                price=price,
                fees=fees,
                amount=float(transaction_money(tx)),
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
    pending = pending_orders(simulation)
    view = _view(db, simulation, [*(h.ticker for h in summary.holdings), *(o.symbol for o in pending)])

    holdings = []
    for h in summary.holdings:
        # As traded on the Simulation Date (the summary's are in the latest basis).
        units = float(Decimal(str(h.units)) / split_factor(view.splits.get(h.ticker.upper(), ()), day))
        holdings.append(
            SimulationHoldingSchema(
                instrument=view.label(h.ticker),
                symbol=None if view.blind else h.ticker,
                name=None if view.blind else view.names.get(h.ticker),
                units=view.units(h.ticker, units, day),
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
    capital = float(simulation.capital)
    return SimulationPortfolioResponse(
        simulation_id=simulation.id,
        sessions_elapsed=view.session(day),
        date=view.date(day),
        currency=simulation.currency,
        capital=capital,
        cash=summary.cash,
        available_cash=float(cash(db, simulation) - reserved(simulation)),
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


def performance_view(db: Session, simulation: Simulation) -> SimulationPerformanceResponse:
    """The Simulated Portfolio's Performance Index and Total Value on each of
    the Benchmark's sessions from the start date to the Simulation Date (the
    Portfolio's history rows are business days; those that aren't sessions
    are left out, so no Market's holidays show). Each point by its session
    count; its date only when Named."""
    day = simulation.simulation_date
    history = compute_history(db, simulation.portfolio, start=simulation.start_date, end=day)
    view = _view(db, simulation, ())
    sessions = {simulation.start_date, *view.sessions}
    points = [
        SimulationPerformancePointSchema(
            session=view.session(d),
            date=view.date(d),
            performance_index=index,
            total_value=total,
        )
        for d, index, total in zip(history.dates, history.performance_index, history.total_value)
        if d in sessions and simulation.start_date <= d <= day
    ]
    return SimulationPerformanceResponse(simulation_id=simulation.id, currency=simulation.currency, points=points)
