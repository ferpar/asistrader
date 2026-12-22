"""Portfolio API endpoints.

Portfolios are private to their owner: every endpoint is scoped to the
authenticated user, and another user's Portfolio answers 404.

A write that changes a Portfolio's Transactions (or creates it) queues a
refresh of its Vigor history, and of the instruments it trades, once
committed (ADR 0008).
"""

from collections.abc import Iterable

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session

from asistrader import tasks
from asistrader.auth.dependencies import get_current_user
from asistrader.db.database import get_db
from asistrader.models.db import PortfolioTransaction, TransactionKind, User
from asistrader.models.schemas import (
    PortfolioCreateRequest,
    PortfolioHistorySchema,
    PortfolioImportRequest,
    PortfolioImportResponse,
    PortfolioImportRowResult,
    PortfolioListResponse,
    PortfolioResponse,
    PortfolioSchema,
    PortfolioSummarySchema,
    PortfolioTransactionCreateRequest,
    PortfolioTransactionListResponse,
    PortfolioTransactionResponse,
    PortfolioTransactionSchema,
    PortfolioUpdateRequest,
    SessionPricesSchema,
    TransactionSessionResponse,
)
from asistrader.services import (
    portfolio_import_service,
    portfolio_service,
    transaction_sessions,
)
from asistrader.services.portfolio_computation_service import PortfolioReplayError
from asistrader.services.portfolio_import_service import ImportFileError
from asistrader.services.portfolio_service import (
    PortfolioNameExistsError,
    PortfolioNotFoundError,
    TransactionFields,
    TransactionNotFoundError,
)
from asistrader.services.ticker_service import TickerValidationError
from asistrader.services.vigor import history

router = APIRouter(prefix="/api/portfolios", tags=["portfolios"])


def _transactions_changed(
    portfolio_id: int, transactions: Iterable[PortfolioTransaction] = ()
) -> None:
    """Queue the refresh of a Portfolio's Vigor history after a committed
    write changed its Transactions, and of the instruments those trade (a
    Holding first bought here has no history yet for TTRR to rank)."""
    tickers = sorted({t.ticker for t in transactions if t.ticker is not None})
    tasks.queue_vigor_refresh(
        [history.portfolio(portfolio_id)] + [history.instrument(t) for t in tickers]
    )


@router.get("", response_model=PortfolioListResponse)
def list_portfolios(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> PortfolioListResponse:
    portfolios = portfolio_service.list_portfolios(db, current_user.id)
    schemas = [PortfolioSchema.model_validate(p) for p in portfolios]
    return PortfolioListResponse(portfolios=schemas, count=len(schemas))


@router.post("", response_model=PortfolioResponse, status_code=201)
def create_portfolio(
    request: PortfolioCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> PortfolioResponse:
    try:
        portfolio = portfolio_service.create_portfolio(
            db, current_user.id, request.name, request.currency
        )
    except PortfolioNameExistsError as e:
        raise HTTPException(status_code=409, detail=str(e))
    _transactions_changed(portfolio.id)
    return PortfolioResponse(
        portfolio=PortfolioSchema.model_validate(portfolio),
        message=f"Portfolio '{portfolio.name}' created",
    )


@router.get("/{portfolio_id}", response_model=PortfolioSchema)
def get_portfolio(
    portfolio_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> PortfolioSchema:
    try:
        portfolio = portfolio_service.get_portfolio(db, current_user.id, portfolio_id)
    except PortfolioNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    return PortfolioSchema.model_validate(portfolio)


@router.patch("/{portfolio_id}", response_model=PortfolioResponse)
def rename_portfolio(
    portfolio_id: int,
    request: PortfolioUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> PortfolioResponse:
    try:
        portfolio = portfolio_service.rename_portfolio(
            db, current_user.id, portfolio_id, request.name
        )
    except PortfolioNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except PortfolioNameExistsError as e:
        raise HTTPException(status_code=409, detail=str(e))
    return PortfolioResponse(
        portfolio=PortfolioSchema.model_validate(portfolio),
        message=f"Portfolio renamed to '{portfolio.name}'",
    )


@router.delete("/{portfolio_id}", status_code=204)
def delete_portfolio(
    portfolio_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Response:
    try:
        portfolio_service.delete_portfolio(db, current_user.id, portfolio_id)
    except PortfolioNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    return Response(status_code=204)


# ── Transactions ──


def _transaction_fields(request: PortfolioTransactionCreateRequest) -> TransactionFields:
    return TransactionFields(
        kind=TransactionKind(request.kind),
        on_date=request.date,
        ticker=request.ticker,
        units=request.units,
        price=request.price,
        fees=request.fees,
        fx_rate=request.fx_rate,
        amount=request.amount,
        note=request.note,
    )


def _describe(transaction: PortfolioTransaction) -> str:
    """"Buy of SPY" or "Deposit of 1,000.00": what a message names."""
    subject = (
        transaction.ticker if transaction.ticker is not None else f"{transaction.amount:,.2f}"
    )
    return f"{transaction.kind.capitalize()} of {subject}"


@router.get("/{portfolio_id}/transactions", response_model=PortfolioTransactionListResponse)
def list_transactions(
    portfolio_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> PortfolioTransactionListResponse:
    try:
        transactions = portfolio_service.list_transactions(db, current_user.id, portfolio_id)
    except PortfolioNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    sessions = transaction_sessions.transaction_sessions(db, transactions)
    schemas = [
        PortfolioTransactionSchema.model_validate(t).model_copy(
            update={"session": _session_schema(sessions.get(t.id))}
        )
        for t in transactions
    ]
    return PortfolioTransactionListResponse(transactions=schemas, count=len(schemas))


def _session_schema(
    session: transaction_sessions.SessionPrices | None,
) -> SessionPricesSchema | None:
    return None if session is None else SessionPricesSchema.model_validate(session)


@router.get("/{portfolio_id}/session", response_model=TransactionSessionResponse)
def get_transaction_session(
    portfolio_id: int,
    ticker: str = Query(..., min_length=1),
    on: date = Query(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> TransactionSessionResponse:
    """The session of a Buy or Sell of `ticker` on `on`, and the stored FX
    rate into the Portfolio's currency: what the Transaction form suggests
    and checks the entered price against (#134)."""
    try:
        portfolio = portfolio_service.get_portfolio(db, current_user.id, portfolio_id)
    except PortfolioNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    symbol = ticker.strip().upper()
    session = transaction_sessions.sessions_on(db, [(symbol, on)]).get((symbol, on))
    return TransactionSessionResponse(
        ticker=symbol,
        on=on,
        session=_session_schema(session),
        fx_rate=transaction_sessions.fx_rate_on(db, symbol, portfolio, on),
    )


@router.post(
    "/{portfolio_id}/transactions",
    response_model=PortfolioTransactionResponse,
    status_code=201,
)
def create_transaction(
    portfolio_id: int,
    request: PortfolioTransactionCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> PortfolioTransactionResponse:
    try:
        transaction = portfolio_service.create_transaction(
            db, current_user.id, portfolio_id, _transaction_fields(request)
        )
    except PortfolioNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except TickerValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except PortfolioReplayError as e:
        raise HTTPException(status_code=422, detail=str(e))
    _transactions_changed(portfolio_id, [transaction])
    return PortfolioTransactionResponse(
        transaction=PortfolioTransactionSchema.model_validate(transaction),
        message=f"{_describe(transaction)} recorded",
    )


@router.put(
    "/{portfolio_id}/transactions/{transaction_id}",
    response_model=PortfolioTransactionResponse,
)
def update_transaction(
    portfolio_id: int,
    transaction_id: int,
    request: PortfolioTransactionCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> PortfolioTransactionResponse:
    """Replace a Transaction. Rejected (422) if the edited list no longer
    replays, e.g. a later Sell would exceed the units held or a later
    Withdrawal the Cash available."""
    try:
        transaction = portfolio_service.update_transaction(
            db,
            current_user.id,
            portfolio_id,
            transaction_id,
            _transaction_fields(request),
        )
    except (PortfolioNotFoundError, TransactionNotFoundError) as e:
        raise HTTPException(status_code=404, detail=str(e))
    except TickerValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except PortfolioReplayError as e:
        raise HTTPException(status_code=422, detail=str(e))
    _transactions_changed(portfolio_id, [transaction])
    return PortfolioTransactionResponse(
        transaction=PortfolioTransactionSchema.model_validate(transaction),
        message=f"{_describe(transaction)} updated",
    )


@router.post(
    "/{portfolio_id}/transactions/import", response_model=PortfolioImportResponse
)
def import_transactions(
    portfolio_id: int,
    request: PortfolioImportRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> PortfolioImportResponse:
    """Import Buys, Sells, Deposits and Withdrawals from CSV text, all or nothing. The rows are
    validated together with the existing Transactions in date order; if any
    row fails (e.g. a Sell exceeding the units held), nothing is recorded and
    every failing row is reported with a reason."""
    try:
        results = portfolio_import_service.import_csv(
            db, current_user.id, portfolio_id, request.csv
        )
    except PortfolioNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ImportFileError as e:
        raise HTTPException(status_code=422, detail=str(e))
    rows = [
        PortfolioImportRowResult(
            row=r.row,
            status=r.status,
            transaction=(
                PortfolioTransactionSchema.model_validate(r.transaction)
                if r.transaction is not None
                else None
            ),
            error=r.error,
        )
        for r in results
    ]
    created = sum(1 for r in rows if r.status == "created")
    failed = sum(1 for r in rows if r.status == "error")
    if created:
        _transactions_changed(
            portfolio_id, [r.transaction for r in results if r.transaction is not None]
        )
    return PortfolioImportResponse(results=rows, created=created, failed=failed)


@router.delete("/{portfolio_id}/transactions/{transaction_id}", status_code=204)
def delete_transaction(
    portfolio_id: int,
    transaction_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Response:
    try:
        portfolio_service.delete_transaction(
            db, current_user.id, portfolio_id, transaction_id
        )
    except (PortfolioNotFoundError, TransactionNotFoundError) as e:
        raise HTTPException(status_code=404, detail=str(e))
    except PortfolioReplayError as e:
        raise HTTPException(status_code=422, detail=str(e))
    _transactions_changed(portfolio_id)
    return Response(status_code=204)


# ── Summary ──


@router.get("/{portfolio_id}/summary", response_model=PortfolioSummarySchema)
def get_summary(
    portfolio_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> PortfolioSummarySchema:
    """Invested, Portfolio Value, Unrealized / Realized / Total Gain and
    Holdings as of today."""
    try:
        summary = portfolio_service.get_summary(db, current_user.id, portfolio_id)
    except PortfolioNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except PortfolioReplayError as e:
        raise HTTPException(status_code=503, detail=str(e))
    return PortfolioSummarySchema.model_validate(summary)


# ── History ──


@router.get("/{portfolio_id}/history", response_model=PortfolioHistorySchema)
def get_history(
    portfolio_id: int,
    start: date | None = Query(None, alias="from"),
    end: date | None = Query(None, alias="to"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> PortfolioHistorySchema:
    """Daily rows (business days, from the first Transaction to today) of
    Invested, Portfolio Value, Unrealized / Realized / Total Gain, Weighted
    Days Open, Simple TIR and XIRR, optionally narrowed with `from` / `to`.
    Computed on request from the current Transactions, so edits are always
    reflected."""
    try:
        history = portfolio_service.get_history(
            db, current_user.id, portfolio_id, start, end
        )
    except PortfolioNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except PortfolioReplayError as e:
        raise HTTPException(status_code=503, detail=str(e))
    return PortfolioHistorySchema.model_validate(history)
