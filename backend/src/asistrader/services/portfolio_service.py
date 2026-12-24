"""Portfolio business logic: Portfolios and their Transactions.

Every operation is scoped to one user — a Portfolio is only ever visible to,
and mutable by, its owner. A Portfolio not owned by the caller is reported as
not found, so its existence never leaks. A Simulated Portfolio isn't one of
the user's Portfolios here: no list shows it and every operation reports it
as not found (its Simulation's endpoints serve it, `simulation.portfolio`).
"""

import logging
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy.orm import Session

from asistrader.models.db import Portfolio, PortfolioTransaction, Ticker, TransactionKind
from asistrader.services import fx_service
from asistrader.services.basket_service import visible_baskets_containing
from asistrader.services.fund_service import get_base_currency
from asistrader.services.portfolio_computation_service import (
    OversellError,
    PortfolioFxUnavailableError,
    PortfolioReplayError,
    SummaryFigures,
    compute_summary,
    replay,
    transactions_of,
)
from asistrader.services.portfolio_history_service import HistoryFigures, compute_history
from asistrader.services.ticker_service import TickerValidationError, ensure_ticker_with_history

logger = logging.getLogger(__name__)


class PortfolioNotFoundError(Exception):
    """Raised when a Portfolio doesn't exist for the given user."""


class TransactionNotFoundError(Exception):
    """Raised when a Transaction doesn't exist in the given Portfolio."""


class PortfolioNameExistsError(Exception):
    """Raised when the user already has a Portfolio with that name."""


class FutureTransactionError(PortfolioReplayError):
    """A Transaction dated after today: a Portfolio only records what happened."""


@dataclass
class TransactionFields:
    """A Transaction as entered, before it is recorded: a Buy or Sell has
    `ticker`, `units` and `price`; a Deposit or Withdrawal has `amount`."""

    kind: TransactionKind
    on_date: date
    ticker: str | None = None
    units: Decimal | None = None
    price: Decimal | None = None
    fees: Decimal = Decimal(0)
    fx_rate: Decimal | None = None
    amount: Decimal | None = None
    note: str | None = None

    def __post_init__(self) -> None:
        if self.ticker is not None:
            self.ticker = self.ticker.strip().upper()

    def write_to(self, transaction: PortfolioTransaction) -> None:
        transaction.kind = self.kind.value
        transaction.date = self.on_date
        transaction.ticker = self.ticker
        transaction.units = self.units
        transaction.price = self.price
        transaction.fees = self.fees
        transaction.fx_rate = self.fx_rate
        transaction.amount = self.amount
        transaction.note = self.note


class TransactionBatchError(Exception):
    """Some Transactions of a batch can't be recorded, so none was.

    `errors` maps the index of each failing Transaction to its reason.
    """

    def __init__(self, errors: dict[int, str]) -> None:
        super().__init__(f"{len(errors)} Transaction(s) can't be recorded")
        self.errors = errors


def list_portfolios(db: Session, user_id: int) -> list[Portfolio]:
    return (
        db.query(Portfolio)
        .filter(Portfolio.user_id == user_id, Portfolio.simulated.is_(False))
        .order_by(Portfolio.name)
        .all()
    )


def portfolios_holding(
    db: Session, user_id: int, symbols: set[str]
) -> dict[str, list[Portfolio]]:
    """For each symbol, the user's Portfolios whose current Holdings include it.

    Holdings come from replaying each Portfolio (the one place they are
    derived), so a fully sold ticker isn't held. Only this user's Portfolios
    are looked at, in name order. A Portfolio whose Transactions can't be
    replayed holds nothing here rather than failing the caller.
    """
    held: dict[str, list[Portfolio]] = {s: [] for s in symbols}
    for portfolio in list_portfolios(db, user_id):
        try:
            open_tickers = replay(db, portfolio).open_tickers()
        except PortfolioReplayError:
            logger.warning("Portfolio %s can't be replayed; skipped", portfolio.id)
            continue
        for symbol in open_tickers:
            if symbol in held:
                held[symbol].append(portfolio)
    return held


def get_portfolio(db: Session, user_id: int, portfolio_id: int) -> Portfolio:
    portfolio = (
        db.query(Portfolio)
        .filter(
            Portfolio.id == portfolio_id,
            Portfolio.user_id == user_id,
            Portfolio.simulated.is_(False),
        )
        .first()
    )
    if portfolio is None:
        raise PortfolioNotFoundError(f"Portfolio with ID {portfolio_id} not found")
    return portfolio


def _ensure_name_free(
    db: Session, user_id: int, name: str, exclude_id: int | None = None
) -> None:
    query = db.query(Portfolio).filter(
        Portfolio.user_id == user_id, Portfolio.name == name, Portfolio.simulated.is_(False)
    )
    if exclude_id is not None:
        query = query.filter(Portfolio.id != exclude_id)
    if query.first():
        raise PortfolioNameExistsError(f"A Portfolio named '{name}' already exists")


def create_portfolio(
    db: Session, user_id: int, name: str, currency: str | None = None
) -> Portfolio:
    name = name.strip()
    _ensure_name_free(db, user_id, name)
    portfolio = Portfolio(
        user_id=user_id,
        name=name,
        currency=(currency or get_base_currency(db, user_id)).upper(),
    )
    db.add(portfolio)
    db.commit()
    db.refresh(portfolio)
    return portfolio


def rename_portfolio(
    db: Session, user_id: int, portfolio_id: int, name: str
) -> Portfolio:
    portfolio = get_portfolio(db, user_id, portfolio_id)
    name = name.strip()
    _ensure_name_free(db, user_id, name, exclude_id=portfolio_id)
    portfolio.name = name
    db.commit()
    db.refresh(portfolio)
    return portfolio


def delete_portfolio(db: Session, user_id: int, portfolio_id: int) -> None:
    portfolio = get_portfolio(db, user_id, portfolio_id)
    db.delete(portfolio)
    db.commit()


# ── Transactions ──


def list_transactions(
    db: Session, user_id: int, portfolio_id: int
) -> list[PortfolioTransaction]:
    portfolio = get_portfolio(db, user_id, portfolio_id)
    return transactions_of(db, portfolio.id)


def _ensure_fx_history(db: Session, currencies: set[str], since: date) -> None:
    """Best-effort FX tracking, so a stored rate exists for the dates being
    replayed.

    Only called when a rate turned out to be missing; a yfinance outage is
    logged and the replay then reports the missing rate itself.
    """
    try:
        result = fx_service.ensure_rates_for(db, sorted(currencies), since)
    except Exception:
        logger.exception("FX sync failed for %s", sorted(currencies))
        return
    for currency, reason in result["errors"].items():
        logger.error("FX sync failed for %s: %s", currency, reason)


def _validate(db: Session, portfolio: Portfolio) -> None:
    """Replay the full Transaction list; on failure undo the pending write."""
    try:
        replay(db, portfolio)
    except PortfolioReplayError:
        db.rollback()
        raise


def _prepare(db: Session, portfolio: Portfolio, fields: TransactionFields) -> None:
    """Check what a Transaction needs before it is recorded.

    A Transaction can't be dated in the future (checked first, so nothing is
    created for one). A Buy or Sell also needs its ticker and FX rate stored;
    a Deposit or Withdrawal needs nothing more (its amount is already in the
    Portfolio's currency).
    """
    if fields.on_date > date.today():
        raise FutureTransactionError("A Transaction can't be in the future")
    if fields.kind.moves_money:
        return
    _prepare_instrument(
        db, portfolio, fields.kind, fields.ticker, fields.on_date, fields.fx_rate
    )


def _prepare_instrument(
    db: Session,
    portfolio: Portfolio,
    kind: TransactionKind,
    symbol: str,
    on_date: date,
    fx_rate: Decimal | None,
) -> None:
    """Make sure the ticker and the FX rate a Buy or Sell needs are stored.

    A Buy of an unknown ticker creates it and loads its history. A Sell can
    only be of a ticker already held, so an unknown one is rejected.
    """
    since = on_date - timedelta(days=fx_service.EARLIEST_DATE_BUFFER_DAYS)
    if kind == TransactionKind.BUY:
        instrument = ensure_ticker_with_history(db, symbol, since)
    else:
        instrument = db.get(Ticker, symbol)
        if instrument is None:
            raise OversellError(f"No units of {symbol} are held to sell")

    if fx_rate is None and instrument.currency:
        try:
            fx_service.convert(db, 1.0, instrument.currency, portfolio.currency, on_date)
        except fx_service.FxRateUnavailable:
            _ensure_fx_history(db, {instrument.currency, portfolio.currency}, since)


def create_transaction(
    db: Session, user_id: int, portfolio_id: int, fields: TransactionFields
) -> PortfolioTransaction:
    """Record a Transaction, validated by replaying the full Transaction list.

    Raises:
        PortfolioNotFoundError: the Portfolio isn't the user's.
        TickerValidationError: a Buy's ticker is unknown to Yahoo too.
        PortfolioReplayError: the list no longer replays — e.g. the Transaction
            can't be costed (no FX rate, no currency), a Sell oversells or a
            Withdrawal exceeds the Cash available.
    """
    portfolio = get_portfolio(db, user_id, portfolio_id)
    _prepare(db, portfolio, fields)

    transaction = PortfolioTransaction(portfolio_id=portfolio.id)
    fields.write_to(transaction)
    db.add(transaction)
    db.flush()
    _validate(db, portfolio)
    db.commit()
    db.refresh(transaction)
    return transaction


def create_transactions(
    db: Session,
    user_id: int,
    portfolio_id: int,
    batch: list[TransactionFields],
    record: bool = True,
) -> list[PortfolioTransaction]:
    """Record a batch of Transactions all together, or none of them.

    With `record=False` the batch is only validated (nothing is recorded and
    an empty list is returned), so a caller can report every error.

    The batch is validated as a whole: the existing Transactions plus the
    whole batch are replayed in date order (batch order within a date, after
    the existing ones), so a Sell may come before its Buy in the batch as
    long as it is dated later. Every failing Transaction is reported: when
    one fails it is set aside and the rest replayed again, so later errors
    don't hide behind the first. A failure caused in an existing Transaction
    (e.g. an earlier Sell making a later existing Sell oversell, or an
    earlier Buy leaving an existing Withdrawal uncovered) is blamed on the
    latest batch Transaction dated on or before it that could cause it.

    Raises:
        PortfolioNotFoundError: the Portfolio isn't the user's.
        TransactionBatchError: at least one Transaction fails; nothing is
            recorded (a ticker created for a Buy stays, like a manual Buy's).
    """
    portfolio = get_portfolio(db, user_id, portfolio_id)
    errors: dict[int, str] = {}
    # Buys first, so a Sell of a ticker the batch itself creates finds it.
    for i in sorted(range(len(batch)), key=lambda i: batch[i].kind != TransactionKind.BUY):
        try:
            _prepare(db, portfolio, batch[i])
        except (TickerValidationError, PortfolioReplayError) as e:
            errors[i] = str(e)

    order = sorted(
        (i for i in range(len(batch)) if i not in errors),
        key=lambda i: (batch[i].on_date, i),
    )
    pending: dict[int, PortfolioTransaction] = {}
    for i in order:
        pending[i] = PortfolioTransaction(portfolio_id=portfolio.id)
        batch[i].write_to(pending[i])
        db.add(pending[i])
    db.flush()

    while True:
        try:
            replay(db, portfolio)
            break
        except PortfolioReplayError as e:
            culprit = _culprit(e, pending)
            if culprit is None:
                db.rollback()
                raise
            errors[culprit] = str(e)
            db.delete(pending.pop(culprit))
            db.flush()

    if errors:
        db.rollback()
        raise TransactionBatchError(errors)
    if not record:
        db.rollback()
        return []
    db.commit()
    for transaction in pending.values():
        db.refresh(transaction)
    return [pending[i] for i in range(len(batch))]


def _culprit(
    error: PortfolioReplayError, pending: dict[int, PortfolioTransaction]
) -> int | None:
    """The batch index to blame for a replay failure, or None if no batch
    Transaction can be blamed."""
    failed = error.transaction
    for i, tx in pending.items():
        if tx is failed:
            return i
    if failed is None:
        return None
    if failed.kind == TransactionKind.WITHDRAWAL.value:
        # Uncovered by money taken out earlier: a Buy or another Withdrawal.
        def could_cause(tx: PortfolioTransaction) -> bool:
            return tx.kind in (TransactionKind.BUY.value, TransactionKind.WITHDRAWAL.value)
    else:
        def could_cause(tx: PortfolioTransaction) -> bool:
            return tx.ticker == failed.ticker
    earlier = [
        i for i, tx in pending.items() if could_cause(tx) and tx.date <= failed.date
    ]
    return max(earlier, key=lambda i: (pending[i].date, i)) if earlier else None


def _get_transaction(
    db: Session, portfolio: Portfolio, transaction_id: int
) -> PortfolioTransaction:
    transaction = (
        db.query(PortfolioTransaction)
        .filter(
            PortfolioTransaction.id == transaction_id,
            PortfolioTransaction.portfolio_id == portfolio.id,
        )
        .first()
    )
    if transaction is None:
        raise TransactionNotFoundError(f"Transaction with ID {transaction_id} not found")
    return transaction


def update_transaction(
    db: Session,
    user_id: int,
    portfolio_id: int,
    transaction_id: int,
    fields: TransactionFields,
) -> PortfolioTransaction:
    """Replace a Transaction's fields (its kind included); the whole list must
    still replay.

    An edit that makes any later Sell oversell, or leaves any later
    Withdrawal uncovered, is rejected and nothing changes. Raises the same
    errors as `create_transaction`, plus `TransactionNotFoundError`.
    """
    portfolio = get_portfolio(db, user_id, portfolio_id)
    transaction = _get_transaction(db, portfolio, transaction_id)
    _prepare(db, portfolio, fields)

    fields.write_to(transaction)
    db.flush()
    _validate(db, portfolio)
    db.commit()
    db.refresh(transaction)
    return transaction


def delete_transaction(
    db: Session, user_id: int, portfolio_id: int, transaction_id: int
) -> None:
    """Delete a Transaction; the remaining list must still replay, so deleting
    a Buy that a later Sell depends on is rejected as an oversell, and a
    Deposit or Sell a later Withdrawal depends on as a Cash shortfall."""
    portfolio = get_portfolio(db, user_id, portfolio_id)
    transaction = _get_transaction(db, portfolio, transaction_id)
    db.delete(transaction)
    db.flush()
    _validate(db, portfolio)
    db.commit()


# ── Summary ──


def get_summary(db: Session, user_id: int, portfolio_id: int) -> SummaryFigures:
    """Invested, Portfolio Value, Unrealized / Realized / Total Gain and
    Holdings as of today, each Holding with the Baskets visible to the user
    that contain it.

    If a valuation-date FX rate is missing, sync the Portfolio's currencies
    once and retry before giving up.
    """
    portfolio = get_portfolio(db, user_id, portfolio_id)
    try:
        summary = compute_summary(db, portfolio)
    except PortfolioFxUnavailableError:
        _sync_portfolio_fx(db, portfolio)
        summary = compute_summary(db, portfolio)
    containing = visible_baskets_containing(db, user_id, [h.ticker for h in summary.holdings])
    for holding in summary.holdings:
        holding.baskets = containing[holding.ticker]
    return summary


def get_history(
    db: Session,
    user_id: int,
    portfolio_id: int,
    start: date | None = None,
    end: date | None = None,
) -> HistoryFigures:
    """The Portfolio's daily rows, one per business day from its first
    Transaction to today, optionally narrowed to [start, end].

    Like the summary, a missing FX rate triggers one sync of the Portfolio's
    currencies and a retry.
    """
    portfolio = get_portfolio(db, user_id, portfolio_id)
    try:
        return compute_history(db, portfolio, start, end)
    except PortfolioFxUnavailableError:
        _sync_portfolio_fx(db, portfolio)
        return compute_history(db, portfolio, start, end)


def _sync_portfolio_fx(db: Session, portfolio: Portfolio) -> None:
    """Load FX rates for the Portfolio's currencies since its first Transaction."""
    transactions = transactions_of(db, portfolio.id)
    symbols = {tx.ticker for tx in transactions if tx.ticker is not None}
    currencies = {
        c
        for (c,) in db.query(Ticker.currency).filter(Ticker.symbol.in_(symbols))
        if c
    } | {portfolio.currency}
    since = min(tx.date for tx in transactions) - timedelta(
        days=fx_service.EARLIEST_DATE_BUFFER_DAYS
    )
    _ensure_fx_history(db, currencies, since)
