"""Portfolio computation: replay Transactions into FIFO Lots, then value them.

This module is the single place where a Portfolio's Holdings are derived.
Every read (summary, and later history and KPIs) and every write validation
goes through `replay`, so a Transaction list always means the same thing
wherever it is looked at. Nothing is persisted: figures are recomputed on
request from Transactions, stored market data and FX rates.

Money is expressed in the Portfolio's currency. A Lot's cost is
`units × price + fees` in the instrument's currency, converted with the
Transaction's own FX rate when one was entered, else the stored rate for the
Transaction's date. A Sell consumes the oldest Lots first (FIFO) and is
rejected if it exceeds the units held at that point of the replay; its
proceeds net of fees, converted the same way, minus the consumed Lots' cost
accumulate into Realized Gain. Both are recorded as dated cash flows for XIRR,
for the Portfolio and per ticker. Each Lot, or part of one, a Sell consumes is
recorded as a Closed Lot: its units and cost, its share of the Sell's proceeds
(by units) and the difference, its Realized Gain. A Sell's Closed Lots add up
to its result, so all of them add up to the Realized Gain.

Splits are applied automatically. Stored closes are split-adjusted (but not
dividend-adjusted, ADR 0002), so Lot units are expressed in that same
split-adjusted basis: a Buy's or Sell's entered units are multiplied by the
product of the ratios of the ticker's split events dated after the
Transaction (its price divided by it), while the Transaction itself keeps
what the user entered. Cost and proceeds are money, so a split never changes
them: Portfolio Value is continuous across a split and the Performance Index
doesn't see it. Portfolio Value uses each instrument's latest stored close
(never the adjusted close) converted at the valuation day's FX rate.

The replay also derives the Portfolio's Cash (ADR 0007), in Portfolio
currency. Deposits and a Sell's net proceeds go into it; a Buy's cost (fees
included) and Withdrawals draw it down. Cash is settled per day: everything
a day brings in is available to everything it takes out, whatever order the
Transactions were entered in (only Cash; Lots are still consumed in entry
order). Buys needing more than the Cash available that day get Implicit
Funding for the shortfall, treated as deposited on that day, so a Portfolio
works without any Deposits; a Sell whose fees exceed its proceeds needs
money like a Buy, so Cash never goes negative. Withdrawals are settled
after the day's Buys and are never implicitly funded: one beyond the Cash
left is rejected (`CashShortfallError`), like an oversell. Implicit Funding
is derived, never stored: editing a Transaction reshapes it. Cash is
reported beside the other figures but never enters them: Portfolio Value,
Invested, the Gains, XIRR and the Performance Index measure the Holdings
only (Deposits and Withdrawals are not among their cash flows), and Total
Value (Portfolio Value + Cash) is the money in the Portfolio.

Each Holding has an Asset Class: its ticker's override if set; else ETF when
the instrument type is ETF; else Domestic Stock when the listing country is
the owner's Home Market, International Stock when it is another country.
A ticker whose instrument type is unknown, or a stock whose listing country
is unknown, is Unclassified until its metadata is backfilled or overridden.
The summary subtotals Holdings per Asset Class, and lists each Holding's
remaining Lots valued at the Holding's price and FX rate, so a Holding's
Unrealized Gain is the sum of its Lots' own.

Each Holding and Lot also has an XIRR, solved like the Portfolio's: a
Holding's over its ticker's Buys and Sells plus its value today, a Lot's
from its remaining cost on its Buy date to its value today. Annualising a few
days blows up, so it is None for a Lot under `XIRR_MIN_DAYS` old and for a
Holding whose oldest remaining Lot is.
"""

from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from sqlalchemy import func
from sqlalchemy.orm import Session

from asistrader import market_data
from asistrader.market_data import FxRateTable
from asistrader.models.db import (
    AssetClass,
    InstrumentType,
    Portfolio,
    PortfolioTransaction,
    Ticker,
    TransactionKind,
)
from asistrader.services import fund_service, fx_service
from asistrader.services.daily_series import CarriedSeries
from asistrader.services.irr_service import _simple_tir, _xirr


class PortfolioReplayError(Exception):
    """A Transaction list that can't be replayed into a valid Portfolio state.

    `transaction`, once raised by `replay`, is the Transaction that failed.
    """

    transaction: PortfolioTransaction | None = None


class PortfolioFxUnavailableError(PortfolioReplayError):
    """No FX rate is available to convert an amount into the Portfolio currency."""


class InstrumentCurrencyUnknownError(PortfolioReplayError):
    """A Transaction's ticker has no known currency, so it can't be converted."""


class OversellError(PortfolioReplayError):
    """A Sell exceeds the units held at that point of the replay (long-only)."""


class CashShortfallError(PortfolioReplayError):
    """A Withdrawal exceeds the Cash available on its date, or a Simulated
    Portfolio's Buy does (it has no Implicit Funding)."""


@dataclass
class Lot:
    """Units bought in one Buy, with their date and cost in Portfolio currency.

    `units` is in the split-adjusted basis of the stored closes, and `price`
    (the Buy's price per unit in the instrument's currency) in that same
    basis. A Sell that consumes part of a Lot shrinks its units and cost pro
    rata; the Lot keeps its original date and price.
    """

    ticker: str
    date: date
    units: Decimal
    cost: float
    price: float


# Below this, a Withdrawal's excess over Cash is float noise, not a shortfall.
_CASH_TOLERANCE = 1e-6


@dataclass
class Cash:
    """A Portfolio's Cash as the replay leaves it, in Portfolio currency
    (ADR 0007), settled once per day.

    During a day, `receive` (Deposits, Sell proceeds), `spend` (Buys, and a
    Sell whose fees exceed its proceeds) and `withdraw` only queue amounts;
    `settle` applies them at the day's close: what came in, then what the
    Buys need (any shortfall is Implicit Funding, accumulated in
    `implicit_funding`), then the Withdrawals, which are never implicitly
    funded. `deposits` and `withdrawals` total the real money moved.

    Without `implicit_funding_allowed` (a Simulated Portfolio's Cash), Buys
    needing more than the Cash available are a `CashShortfallError` too.
    """

    implicit_funding_allowed: bool = True
    balance: float = 0.0
    implicit_funding: float = 0.0
    deposits: float = 0.0
    withdrawals: float = 0.0
    _incoming: float = 0.0
    _needed: float = 0.0
    _withdrawing: list[tuple[PortfolioTransaction, float]] = field(default_factory=list)
    _spending: list[PortfolioTransaction] = field(default_factory=list)

    def receive(self, amount: float) -> None:
        """Money in. A negative amount (fees beyond proceeds) is money needed."""
        if amount >= 0:
            self._incoming += amount
        else:
            self._needed -= amount

    def spend(self, amount: float, tx: PortfolioTransaction | None = None) -> None:
        self._needed += amount
        if tx is not None:
            self._spending.append(tx)

    def deposit(self, amount: float) -> None:
        self.deposits += amount
        self._incoming += amount

    def withdraw(self, tx: PortfolioTransaction, amount: float) -> None:
        self._withdrawing.append((tx, amount))

    def settle(self) -> None:
        """Close the day. Raises `CashShortfallError` (with `transaction` set)
        for the first Withdrawal the Cash left can't cover, or without
        Implicit Funding for the day's last Buy when the Buys can't be."""
        available = self.balance + self._incoming
        shortfall = self._needed - available
        spending, self._spending = self._spending, []
        if shortfall > _CASH_TOLERANCE and not self.implicit_funding_allowed:
            tx = spending[-1] if spending else None
            error = CashShortfallError(
                f"Buys of {self._needed:,.2f}"
                + (f" on {tx.date.isoformat()}" if tx is not None else "")
                + f" exceed the {available:,.2f} Cash available (short by {shortfall:,.2f})"
            )
            error.transaction = tx
            self._incoming, self._needed, self._withdrawing = 0.0, 0.0, []
            raise error
        if shortfall > 0:
            if self.implicit_funding_allowed:
                self.implicit_funding += shortfall
            available = 0.0
        else:
            available -= self._needed
        withdrawing = self._withdrawing
        self._incoming, self._needed, self._withdrawing = 0.0, 0.0, []
        for tx, amount in withdrawing:
            if amount > available + _CASH_TOLERANCE:
                error = CashShortfallError(
                    f"Withdrawal of {amount:,.2f} on {tx.date.isoformat()} exceeds the "
                    f"{available:,.2f} Cash available then (short by {amount - available:,.2f})"
                )
                error.transaction = tx
                raise error
            available = max(0.0, available - amount)
            self.withdrawals += amount
        self.balance = available


@dataclass
class ClosedLot:
    """A Lot, or the part of one, consumed by a Sell (GLOSSARY: Closed Lot).

    `units` is in the split-adjusted basis, as is each price (in the
    instrument's currency). `cost` is the consumed part of the Lot's cost and
    `proceeds` the Sell's proceeds net of fees shared by units, both in
    Portfolio currency.
    """

    sell_transaction_id: int
    ticker: str
    # The instrument's currency, which the prices are in.
    currency: str
    buy_date: date
    sell_date: date
    units: Decimal
    buy_price: float
    sell_price: float
    cost: float
    proceeds: float

    @property
    def realized_gain(self) -> float:
        return self.proceeds - self.cost

    @property
    def realized_gain_pct(self) -> float | None:
        return self.realized_gain / self.cost if self.cost else None

    @property
    def days_held(self) -> int:
        return (self.sell_date - self.buy_date).days


@dataclass
class Ledger:
    """The state a Transaction list leaves a Portfolio in: open Lots per ticker,
    the Realized Gain accumulated by Sells, and the dated cash flows in
    Portfolio currency (Buys negative incl. fees, Sells positive net of fees).
    `cash` is the Cash those flows leave, with its Implicit Funding."""

    currency: str
    realized_gain: float = 0.0
    lots: dict[str, list[Lot]] = field(default_factory=lambda: defaultdict(list))
    instrument_currency: dict[str, str] = field(default_factory=dict)
    # Latest Transaction price per ticker, split-adjusted like the Lots: the
    # valuation fallback before an instrument's first stored close.
    last_price: dict[str, tuple[date, float]] = field(default_factory=dict)
    cash_flows: list[tuple[date, float]] = field(default_factory=list)
    # The same cash flows, per ticker: a Holding's XIRR.
    ticker_cash_flows: dict[str, list[tuple[date, float]]] = field(
        default_factory=lambda: defaultdict(list)
    )
    cash: Cash = field(default_factory=Cash)
    # What each Sell consumed, in replay order (oldest Lot first per Sell).
    closed_lots: list[ClosedLot] = field(default_factory=list)

    def add_cash_flow(self, ticker: str, day: date, amount: float) -> None:
        self.cash_flows.append((day, amount))
        self.ticker_cash_flows[ticker].append((day, amount))

    def open_tickers(self) -> list[str]:
        return sorted(t for t, lots in self.lots.items() if lots)


@dataclass
class LotFigures:
    """One remaining Lot of a Holding, valued like the Holding: `buy_price`
    is in the instrument's currency (split-adjusted like `units`), money in
    Portfolio currency. A partly sold Lot shows what remains of it."""

    date: date
    units: float
    buy_price: float
    cost: float
    value: float
    unrealized_gain: float
    unrealized_gain_pct: float | None
    days_open: int
    xirr: float | None = None


@dataclass
class HoldingFigures:
    ticker: str
    name: str | None
    currency: str
    units: float
    cost: float
    value: float
    weight: float | None
    unrealized_gain: float
    unrealized_gain_pct: float | None
    last_price: float
    last_price_date: date
    asset_class: str
    asset_class_override: str | None
    weighted_days_open: float | None
    xirr: float | None = None
    # Remaining Lots, oldest first; their figures add up to the Holding's.
    lots: list[LotFigures] = field(default_factory=list)
    # Visible Baskets containing the instrument; filled per user by
    # portfolio_service.get_summary, since visibility depends on who asks.
    baskets: list = field(default_factory=list)


@dataclass
class AssetClassFigures:
    """Subtotals of the Holdings in one Asset Class. `weight` is the class's
    share of Portfolio Value; `weighted_days_open` is over the class's Lots."""

    asset_class: str
    count: int
    invested: float
    portfolio_value: float
    unrealized_gain: float
    unrealized_gain_pct: float | None
    weighted_days_open: float | None
    weight: float | None
    tickers: list[str]


@dataclass
class SummaryFigures:
    currency: str
    as_of: date
    invested: float
    portfolio_value: float
    unrealized_gain: float
    unrealized_gain_pct: float | None
    realized_gain: float
    total_gain: float
    holdings: list[HoldingFigures]
    weighted_days_open: float | None = None
    simple_tir: float | None = None
    xirr: float | None = None
    asset_classes: list[AssetClassFigures] = field(default_factory=list)
    # ADR 0007: Cash and Implicit Funding to date; Total Value is
    # Portfolio Value + Cash.
    cash: float = 0.0
    implicit_funding: float = 0.0
    total_value: float = 0.0
    # Every Closed Lot, in replay order; their Realized Gains add up to
    # `realized_gain`.
    closed_lots: list[ClosedLot] = field(default_factory=list)
    deposits: float = 0.0
    withdrawals: float = 0.0


def _to_portfolio_currency(
    rates: FxRateTable, amount: float, from_ccy: str, to_ccy: str, on_date: date
) -> float:
    """Convert a Transaction's amount at the stored rate for its date (within
    the FX port's fallback window)."""
    try:
        return rates.convert(amount, from_ccy, to_ccy, on_date)
    except fx_service.FxRateUnavailable as e:
        raise PortfolioFxUnavailableError(
            f"No {from_ccy}→{to_ccy} FX rate for {on_date.isoformat()}; "
            "enter the FX rate you paid"
        ) from e


def _transaction_amount(
    rates: FxRateTable,
    tx: PortfolioTransaction,
    native_amount: float,
    instrument_ccy: str,
    portfolio_ccy: str,
) -> float:
    """Convert a Transaction's amount at its entered FX rate, else the stored one."""
    if tx.fx_rate is not None:
        return native_amount * float(tx.fx_rate)
    return _to_portfolio_currency(
        rates, native_amount, instrument_ccy, portfolio_ccy, tx.date
    )


@dataclass(frozen=True)
class _Consumed:
    """The part of one Lot a Sell consumed: its units and cost, and the Lot's
    date and price (as they were, since a Lot shrinks as it is consumed)."""

    date: date
    price: float
    units: Decimal
    cost: float


def _consume_fifo(
    lots: list[Lot], units: Decimal, factor: Decimal, tx: PortfolioTransaction
) -> list[_Consumed]:
    """Remove `units` (split-adjusted) from the oldest Lots first; return the
    part of each Lot consumed, oldest first. `factor` converts the Sell's
    entered units into that basis.

    Raises `OversellError` (leaving `lots` untouched) when fewer units are held.
    """
    held = sum((lot.units for lot in lots), Decimal(0))
    if units > held:
        held_then = held / factor
        raise OversellError(
            f"Sell of {Decimal(tx.units).normalize():f} {tx.ticker} on "
            f"{tx.date.isoformat()} exceeds the {held_then.normalize():f} units held then"
        )
    consumed: list[_Consumed] = []
    remaining = units
    while remaining > 0:
        lot = lots[0]
        if lot.units <= remaining:
            consumed.append(_Consumed(lot.date, lot.price, lot.units, lot.cost))
            remaining -= lot.units
            lots.pop(0)
        else:
            part = lot.cost * float(remaining / lot.units)
            consumed.append(_Consumed(lot.date, lot.price, remaining, part))
            lot.cost -= part
            lot.units -= remaining
            remaining = Decimal(0)
    return consumed


def _close_lots(
    ledger: Ledger,
    tx: PortfolioTransaction,
    consumed: list[_Consumed],
    units: Decimal,
    proceeds: float,
    sell_price: float,
) -> None:
    """Record a Sell's Closed Lots, sharing its `proceeds` by units. The last
    part takes what the others leave, so the shares add up to `proceeds`."""
    shared = 0.0
    for i, part in enumerate(consumed):
        if i == len(consumed) - 1:
            share = proceeds - shared
        else:
            share = proceeds * float(part.units / units)
            shared += share
        ledger.closed_lots.append(
            ClosedLot(
                sell_transaction_id=tx.id,
                ticker=tx.ticker,
                currency=ledger.instrument_currency[tx.ticker],
                buy_date=part.date,
                sell_date=tx.date,
                units=part.units,
                buy_price=part.price,
                sell_price=sell_price,
                cost=part.cost,
                proceeds=share,
            )
        )


class _SplitFactors:
    """Per ticker, the factor that turns units entered on a date into the
    split-adjusted basis of the stored closes: the product of the ratios of
    the split events dated after it."""

    def __init__(self, db: Session, symbols: set[str]) -> None:
        self._splits = market_data.splits(db).get_splits(sorted(symbols))

    def at(self, symbol: str, on_date: date) -> Decimal:
        factor = Decimal(1)
        for split in self._splits.get(symbol.upper(), ()):
            if split.date > on_date:
                factor *= split.ratio
        return factor


def _apply(
    rates: FxRateTable,
    ledger: Ledger,
    tx: PortfolioTransaction,
    ccy: str | None,
    factors: _SplitFactors,
) -> None:
    """Apply one Transaction to the Ledger: a Buy or Sell in the split-adjusted
    basis, a Deposit or Withdrawal to Cash only."""
    if tx.kind == TransactionKind.DEPOSIT.value:
        ledger.cash.deposit(float(tx.amount))
        return
    if tx.kind == TransactionKind.WITHDRAWAL.value:
        ledger.cash.withdraw(tx, float(tx.amount))
        return
    if ccy is None:
        raise InstrumentCurrencyUnknownError(f"The currency of {tx.ticker} is unknown")
    ledger.instrument_currency[tx.ticker] = ccy

    factor = factors.at(tx.ticker, tx.date)
    units = Decimal(tx.units) * factor
    if tx.kind == TransactionKind.BUY.value:
        native_cost = float(Decimal(tx.units) * Decimal(tx.price) + Decimal(tx.fees or 0))
        cost = _transaction_amount(rates, tx, native_cost, ccy, ledger.currency)
        ledger.lots[tx.ticker].append(
            Lot(
                ticker=tx.ticker,
                date=tx.date,
                units=units,
                cost=cost,
                price=float(Decimal(tx.price) / factor),
            )
        )
        ledger.add_cash_flow(tx.ticker, tx.date, -cost)
        ledger.cash.spend(cost, tx)
    elif tx.kind == TransactionKind.SELL.value:
        consumed = _consume_fifo(ledger.lots[tx.ticker], units, factor, tx)
        # Summed part by part in FIFO order, as always: Realized Gain unchanged.
        consumed_cost = 0.0
        for part in consumed:
            consumed_cost += part.cost
        native_proceeds = float(Decimal(tx.units) * Decimal(tx.price) - Decimal(tx.fees or 0))
        proceeds = _transaction_amount(rates, tx, native_proceeds, ccy, ledger.currency)
        ledger.realized_gain += proceeds - consumed_cost
        _close_lots(
            ledger, tx, consumed, units, proceeds, float(Decimal(tx.price) / factor)
        )
        ledger.add_cash_flow(tx.ticker, tx.date, proceeds)
        ledger.cash.receive(proceeds)
    else:
        raise PortfolioReplayError(f"Unsupported Transaction kind: {tx.kind}")
    ledger.last_price[tx.ticker] = (tx.date, float(Decimal(tx.price) / factor))


def _transaction_rates(
    db: Session,
    portfolio: Portfolio,
    transactions: list[PortfolioTransaction],
    currencies: dict[str, str | None],
) -> FxRateTable:
    """One FX rate table for every Transaction's conversion: its instruments'
    currencies and the Portfolio's, over the Transactions' dates."""
    if not transactions:
        return FxRateTable(start=date.today(), end=date.today())
    days = [tx.date for tx in transactions]
    wanted = {portfolio.currency} | {c for c in currencies.values() if c}
    return market_data.fx(db).rate_table(sorted(wanted), min(days), max(days))


def transactions_of(db: Session, portfolio_id: int) -> list[PortfolioTransaction]:
    """A Portfolio's Transactions in replay order (date, then entry order)."""
    return (
        db.query(PortfolioTransaction)
        .filter(PortfolioTransaction.portfolio_id == portfolio_id)
        .order_by(PortfolioTransaction.date, PortfolioTransaction.id)
        .all()
    )


def first_transaction_date(db: Session, portfolio_id: int) -> date | None:
    """The date of a Portfolio's first Transaction, or None without any."""
    return db.query(func.min(PortfolioTransaction.date)).filter(
        PortfolioTransaction.portfolio_id == portfolio_id
    ).scalar()


def instruments_of(db: Session, portfolio_id: int) -> set[str]:
    """Every ticker a Portfolio's Transactions have touched."""
    return {
        symbol
        for (symbol,) in db.query(PortfolioTransaction.ticker)
        .filter(
            PortfolioTransaction.portfolio_id == portfolio_id,
            PortfolioTransaction.ticker.isnot(None),
        )
        .distinct()
    }


def replay(
    db: Session,
    portfolio: Portfolio,
    on_new_date: Callable[[date, Ledger], None] | None = None,
) -> Ledger:
    """Replay the Portfolio's Transactions in date order into FIFO Lots.
    A Simulated Portfolio's Buys get no Implicit Funding: one beyond the
    Cash is a `CashShortfallError`.

    `on_new_date(d, ledger)`, if given, is called just before the first
    Transaction dated `d` is applied, so `ledger` is the state at the close
    of every day before `d` (Cash settled). It lets the daily history walk the replay once
    instead of replaying again for each day.

    Raises a `PortfolioReplayError` subclass when the list can't be replayed.
    """
    transactions = transactions_of(db, portfolio.id)
    symbols = {tx.ticker for tx in transactions if tx.ticker is not None}
    currencies = dict(
        db.query(Ticker.symbol, Ticker.currency).filter(Ticker.symbol.in_(symbols)).all()
    )

    factors = _SplitFactors(db, symbols)
    rates = _transaction_rates(db, portfolio, transactions, currencies)
    ledger = Ledger(
        currency=portfolio.currency,
        cash=Cash(implicit_funding_allowed=not portfolio.simulated),
    )
    replayed_date: date | None = None
    for tx in transactions:
        if tx.date != replayed_date:
            if replayed_date is not None:
                ledger.cash.settle()
            if on_new_date is not None:
                on_new_date(tx.date, ledger)
            replayed_date = tx.date
        try:
            _apply(rates, ledger, tx, currencies.get(tx.ticker), factors)
        except PortfolioReplayError as e:
            e.transaction = tx
            raise
    ledger.cash.settle()

    return ledger


def weighted_days_open(lots: list[Lot], as_of: date) -> float | None:
    """Calendar-day age of the remaining Lots on `as_of`, weighted by cost.

    Σ(age × cost) / Σ cost; None when there are no Lots (or no cost to weigh).
    A partly sold Lot counts with its original date and remaining cost.
    """
    total_cost = sum(lot.cost for lot in lots)
    if not lots or not total_cost:
        return None
    return sum((as_of - lot.date).days * lot.cost for lot in lots) / total_cost


def simple_tir(unrealized_gain_pct: float | None, wdo: float | None) -> float | None:
    """Relative Unrealized Gain annualised linearly over Weighted Days Open,
    as the user's spreadsheet does. None when either is undefined or WDO is 0."""
    if unrealized_gain_pct is None or not wdo:
        return None
    return _simple_tir(unrealized_gain_pct, wdo)


def portfolio_xirr(
    cash_flows: list[tuple[date, float]],
    as_of: date,
    portfolio_value: float,
    guess: float | None = None,
) -> float | None:
    """XIRR of the cash flows up to `as_of`, with the Portfolio Value on that
    day as terminal inflow. None when undefined (see `irr_service._xirr`).
    `guess`, a rate near the answer, only makes the solve faster."""
    flows = [(d, cf) for d, cf in cash_flows if d <= as_of]
    return _xirr([*flows, (as_of, portfolio_value)], guess)


# Below this age (calendar days) an annualised return blows up: no XIRR.
XIRR_MIN_DAYS = 30


def holding_xirr(
    cash_flows: list[tuple[date, float]], lots: list[Lot], as_of: date, value: float
) -> float | None:
    """XIRR of a Holding: its ticker's cash flows (Buys and Sells, including
    those of Lots since sold) with its value on `as_of` as terminal inflow.
    None when its oldest remaining Lot is under `XIRR_MIN_DAYS` old or no
    solution exists."""
    if not lots or (as_of - lots[0].date).days < XIRR_MIN_DAYS:
        return None
    return portfolio_xirr(cash_flows, as_of, value)


def lot_xirr(lot: Lot, as_of: date, value: float) -> float | None:
    """XIRR of a remaining Lot: the annualised compound return from its
    remaining cost on its Buy date to its `value` on `as_of`. None when the
    Lot is under `XIRR_MIN_DAYS` old or no solution exists."""
    if (as_of - lot.date).days < XIRR_MIN_DAYS:
        return None
    return _xirr([(lot.date, -lot.cost), (as_of, value)])


@dataclass(frozen=True)
class Gain:
    """Unrealized Gain (absolute and relative to Invested) and Total Gain."""

    unrealized: float
    unrealized_pct: float | None
    total: float


def gain(value: float, invested: float, realized: float = 0.0) -> Gain:
    """The one Gain computation: Unrealized = value − invested (relative to
    invested, None when nothing is invested); Total = Unrealized + realized."""
    unrealized = value - invested
    return Gain(
        unrealized=unrealized,
        unrealized_pct=unrealized / invested if invested else None,
        total=unrealized + realized,
    )


class Valuation:
    """Values a Portfolio's Holdings on non-decreasing days, the same way for
    the summary and every history row.

    An instrument is priced at its latest stored close on or before the day
    (so a market holiday carries it forward); before its first stored close,
    at its latest Transaction price (split-adjusted, from the Ledger). Money
    is converted into the Portfolio currency at the day's FX rate: the latest
    stored rate on or before it, however old. It prices days from `start`
    to `end` only: the raw closes of `symbols` (every instrument it will be
    asked to price) are read in one market-data read over those days, and
    each one's last bar before `start` (the close carried into it) in
    another, never their whole stored history; rates once per currency.
    """

    def __init__(
        self, db: Session, currency: str, start: date, end: date, symbols: Iterable[str]
    ) -> None:
        self._db = db
        self._currency = currency
        self._start = start
        self._end = end
        self._closes: dict[str, CarriedSeries] = {}
        self._load_closes(symbols)
        self._rates = fx_service.RateTable(db, end)

    def _load_closes(self, symbols: Iterable[str]) -> None:
        wanted = sorted(set(symbols) - self._closes.keys())
        if not wanted:
            return
        bars = market_data.bars(self._db)
        before = bars.get_bars_before(wanted, self._start)
        closes = bars.get_closes(wanted, start=self._start, end=self._end)
        for symbol in wanted:
            carried = before[symbol.upper()]
            points = closes[symbol.upper()].raw()
            if carried is not None and carried.close is not None:
                points = [(carried.date, carried.close), *points]
            self._closes[symbol] = CarriedSeries(points)

    def _close_series(self, symbol: str) -> CarriedSeries:
        if symbol not in self._closes:
            # Not announced up front: still priced, at the cost of a read.
            self._load_closes([symbol])
        return self._closes[symbol]

    def price(self, ledger: Ledger, symbol: str, day: date) -> tuple[date, float]:
        """The instrument's (date, price) used on `day`."""
        series = self._close_series(symbol)
        close = series.at(day)
        if close is None:
            return ledger.last_price[symbol]
        return series.date, close

    def fx_factor(self, currency: str, day: date) -> float:
        """Portfolio-currency units per unit of `currency` on `day`."""
        try:
            return self._rates.factor(currency, self._currency, day)
        except fx_service.FxRateUnavailable as e:
            raise PortfolioFxUnavailableError(str(e)) from e


def classify(
    instrument_type: str | None,
    listing_country: str | None,
    override: str | None,
    home_market: str,
) -> AssetClass:
    """A ticker's Asset Class for a user with the given Home Market."""
    if override:
        return AssetClass(override)
    if instrument_type is None:
        return AssetClass.UNCLASSIFIED
    if instrument_type == InstrumentType.ETF.value:
        return AssetClass.ETF
    if listing_country is None:
        return AssetClass.UNCLASSIFIED
    if listing_country == home_market:
        return AssetClass.DOMESTIC_STOCK
    return AssetClass.INTERNATIONAL_STOCK


def _asset_class_subtotals(
    holdings: list[HoldingFigures], ledger: Ledger, as_of: date, portfolio_value: float
) -> list[AssetClassFigures]:
    """One subtotal per Asset Class that has Holdings, in `AssetClass` order."""
    subtotals = []
    for asset_class in AssetClass:
        members = [h for h in holdings if h.asset_class == asset_class.value]
        if not members:
            continue
        invested = sum(h.cost for h in members)
        value = sum(h.value for h in members)
        g = gain(value, invested)
        subtotals.append(
            AssetClassFigures(
                asset_class=asset_class.value,
                count=len(members),
                invested=invested,
                portfolio_value=value,
                unrealized_gain=g.unrealized,
                unrealized_gain_pct=g.unrealized_pct,
                weighted_days_open=weighted_days_open(
                    [lot for h in members for lot in ledger.lots[h.ticker]], as_of
                ),
                weight=value / portfolio_value if portfolio_value else None,
                tickers=[h.ticker for h in members],
            )
        )
    return subtotals


def _lot_figures(lot: Lot, unit_value: float, as_of: date) -> LotFigures:
    """A remaining Lot valued at `unit_value` (Portfolio currency per unit)."""
    value = float(lot.units) * unit_value
    g = gain(value, lot.cost)
    return LotFigures(
        date=lot.date,
        units=float(lot.units),
        buy_price=lot.price,
        cost=lot.cost,
        value=value,
        unrealized_gain=g.unrealized,
        unrealized_gain_pct=g.unrealized_pct,
        days_open=(as_of - lot.date).days,
        xirr=lot_xirr(lot, as_of, value),
    )


def compute_summary(
    db: Session, portfolio: Portfolio, as_of: date | None = None
) -> SummaryFigures:
    """Invested, Portfolio Value, Unrealized / Realized / Total Gain,
    Weighted Days Open, Simple TIR, XIRR, Cash, Implicit Funding, Total Value,
    Deposits and Withdrawals to date, and Holdings (each with its XIRR and its Lots') as of `as_of` (today by
    default).

    Holdings are valued by `Valuation` on `as_of`, exactly like the history
    rows, so the money figures equal the history's last row. An instrument
    with no stored close yet is valued at its latest Transaction price, so a
    fresh Buy still shows up instead of vanishing.
    """
    as_of = as_of or date.today()
    ledger = replay(db, portfolio)
    tickers = {
        t.symbol: t
        for t in db.query(Ticker).filter(Ticker.symbol.in_(ledger.open_tickers()))
    }
    home_market = fund_service.get_home_market(db, portfolio.user_id)
    valuation = Valuation(db, portfolio.currency, as_of, as_of, ledger.open_tickers())

    rows: list[dict] = []
    for symbol in ledger.open_tickers():
        lots = ledger.lots[symbol]
        units = sum((lot.units for lot in lots), Decimal(0))
        cost = sum(lot.cost for lot in lots)
        price_date, price = valuation.price(ledger, symbol, as_of)
        ccy = ledger.instrument_currency[symbol]
        fx = valuation.fx_factor(ccy, as_of)
        value = float(units) * price * fx
        rows.append(
            dict(
                ticker=symbol,
                name=tickers[symbol].name,
                currency=ccy,
                units=float(units),
                cost=cost,
                value=value,
                last_price=price,
                last_price_date=price_date,
                asset_class=classify(
                    tickers[symbol].instrument_type,
                    tickers[symbol].listing_country,
                    tickers[symbol].asset_class_override,
                    home_market,
                ).value,
                asset_class_override=tickers[symbol].asset_class_override,
                weighted_days_open=weighted_days_open(lots, as_of),
                xirr=holding_xirr(ledger.ticker_cash_flows[symbol], lots, as_of, value),
                lots=[_lot_figures(lot, price * fx, as_of) for lot in lots],
            )
        )

    invested = sum(r["cost"] for r in rows)
    portfolio_value = sum(r["value"] for r in rows)
    holdings = []
    for r in rows:
        g = gain(r["value"], r["cost"])
        holdings.append(
            HoldingFigures(
                **r,
                weight=r["value"] / portfolio_value if portfolio_value else None,
                unrealized_gain=g.unrealized,
                unrealized_gain_pct=g.unrealized_pct,
            )
        )
    total = gain(portfolio_value, invested, ledger.realized_gain)
    wdo = weighted_days_open(
        [lot for lots in ledger.lots.values() for lot in lots], as_of
    )
    return SummaryFigures(
        currency=portfolio.currency,
        as_of=as_of,
        invested=invested,
        portfolio_value=portfolio_value,
        unrealized_gain=total.unrealized,
        unrealized_gain_pct=total.unrealized_pct,
        realized_gain=ledger.realized_gain,
        total_gain=total.total,
        holdings=holdings,
        weighted_days_open=wdo,
        simple_tir=simple_tir(total.unrealized_pct, wdo),
        xirr=portfolio_xirr(ledger.cash_flows, as_of, portfolio_value),
        asset_classes=_asset_class_subtotals(holdings, ledger, as_of, portfolio_value),
        cash=ledger.cash.balance,
        implicit_funding=ledger.cash.implicit_funding,
        total_value=portfolio_value + ledger.cash.balance,
        closed_lots=ledger.closed_lots,
        deposits=ledger.cash.deposits,
        withdrawals=ledger.cash.withdrawals,
    )
