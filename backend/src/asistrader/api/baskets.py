"""Basket API endpoints.

Every endpoint is scoped to what the authenticated user can see. Writes
(create, rename, set Style, delete, copy, add/remove member, import) only ever
touch the user's own Personal Baskets: Curated Baskets answer 403 to any write,
and another user's Personal Basket answers 404 so its existence never leaks.

A write that changes a Basket's members (create, copy, add/remove member,
import) queues a refresh of its Vigor history once committed (ADR 0008).
"""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from asistrader import tasks
from asistrader.auth.dependencies import get_current_user
from asistrader.db.database import get_db
from asistrader.models.basket_style import STYLES, BasketStyle
from asistrader.models.db import Basket, User
from asistrader.models.schemas import (
    BasketCopyRequest,
    BasketCreateRequest,
    BasketImportCreateRequest,
    BasketImportEntrySchema,
    BasketImportPreviewResponse,
    BasketImportRequest,
    BasketImportResponse,
    BasketListResponse,
    BasketMemberAddRequest,
    BasketMemberSchema,
    BasketMembersResponse,
    BasketSchema,
    BasketStyleListResponse,
    BasketStyleSchema,
    BasketUpdateRequest,
    BulkMarketDataResponse,
    HoldingPortfolioSchema,
    CloseSeriesSchema,
)
from asistrader.services import basket_import_service, basket_service, portfolio_service
from asistrader.services.basket_import_service import ImportPlan, ImportResult, ImportTextError
from asistrader.services.basket_service import (
    BasketMemberExistsError,
    BasketMemberNotFoundError,
    BasketNameExistsError,
    BasketNotFoundError,
    BasketReadOnlyError,
    IndexSeries,
)
from asistrader.services.ticker_service import TickerValidationError
from asistrader.services.vigor import history

router = APIRouter(prefix="/api/baskets", tags=["baskets"])


def _columnar(series: IndexSeries) -> dict[str, list]:
    """A Basket Index in the bulk market-data series shape.

    The index is built from adjusted closes, so it is its own adjusted close:
    `adj_close` repeats `close`, letting any consumer of market-data series
    (including the Momentum Score, which reads adjusted closes) take it as is.
    """
    dates, levels = series
    return {"dates": [d.isoformat() for d in dates], "close": levels, "adj_close": levels}


@contextmanager
def _write_errors() -> Iterator[None]:
    """Map Basket write failures to HTTP.

    Unseen Basket or member → 404, Curated → 403, name taken or already a
    member → 409, symbol Yahoo doesn't know or import text that can't be
    read → 400.
    """
    try:
        yield
    except (BasketNotFoundError, BasketMemberNotFoundError) as e:
        raise HTTPException(status_code=404, detail=str(e))
    except BasketReadOnlyError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except (BasketMemberExistsError, BasketNameExistsError) as e:
        raise HTTPException(status_code=409, detail=str(e))
    except (TickerValidationError, ImportTextError) as e:
        raise HTTPException(status_code=400, detail=str(e))


def _schema(basket: Basket) -> BasketSchema:
    return BasketSchema(
        id=basket.id,
        kind=basket.kind,
        name=basket.name,
        description=basket.description,
        slug=basket.slug,
        style=BasketStyleSchema.of(BasketStyle(basket.style)) if basket.style else None,
        members=[m.ticker for m in basket.members],
        member_markets={
            m.ticker: m.ticker_rel.listing_country if m.ticker_rel else None for m in basket.members
        },
    )


def _entries(plan: ImportPlan) -> list[BasketImportEntrySchema]:
    return [
        BasketImportEntrySchema(
            input=e.input,
            status=e.status.value,
            symbol=e.symbol,
            name=e.name,
            market=e.market,
            new=e.new,
            candidates=list(e.candidates),
            reason=e.reason,
        )
        for e in plan.entries
    ]


def _preview_response(plan: ImportPlan) -> BasketImportPreviewResponse:
    return BasketImportPreviewResponse(
        entries=_entries(plan), to_add=len(plan.to_add), skipped=plan.skipped, blocked=plan.blocked
    )


def _members_changed(basket_id: int) -> None:
    """Queue the refresh of a Basket's Vigor history after a committed write
    changed its members."""
    tasks.queue_vigor_refresh([history.basket(basket_id)])


def _import_response(result: ImportResult) -> BasketImportResponse:
    plan = result.plan
    if result.basket is not None:
        _members_changed(result.basket.id)
    return BasketImportResponse(
        entries=_entries(plan),
        added=len(plan.to_add) if result.basket is not None else 0,
        skipped=plan.skipped,
        blocked=plan.blocked,
        basket=_schema(result.basket) if result.basket is not None else None,
    )


@router.get("", response_model=BasketListResponse)
def list_baskets(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> BasketListResponse:
    """Every Basket the user can see: all Curated ones plus their Personal ones."""
    baskets = [_schema(b) for b in basket_service.get_visible_baskets(db, current_user.id)]
    return BasketListResponse(baskets=baskets, count=len(baskets))


@router.post("", response_model=BasketSchema, status_code=201)
def create_basket(
    request: BasketCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> BasketSchema:
    """Create an empty Personal Basket, visible only to the current user."""
    with _write_errors():
        basket = basket_service.create_personal_basket(
            db, current_user.id, request.name, request.description
        )
    _members_changed(basket.id)
    return _schema(basket)


# Declared before /{basket_id} so "styles" is never parsed as a Basket id.
@router.get("/styles", response_model=BasketStyleListResponse)
def list_styles(current_user: User = Depends(get_current_user)) -> BasketStyleListResponse:
    """The five Styles a Basket may carry, with their drivers and sensitivities.

    A fixed set (users can't add one), served so pickers and hovers read the
    same words as the backend.
    """
    return BasketStyleListResponse(styles=[BasketStyleSchema.of(s) for s in STYLES])


@router.post("/import/preview", response_model=BasketImportPreviewResponse)
def preview_new_basket_import(
    request: BasketImportRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> BasketImportPreviewResponse:
    """Resolve the text's entries for a new Basket; nothing is written."""
    with _write_errors():
        plan = basket_import_service.preview(db, current_user.id, request.text)
    return _preview_response(plan)


@router.post("/import", response_model=BasketImportResponse)
def import_new_basket(
    request: BasketImportCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> BasketImportResponse:
    """Create a Personal Basket from the text's instruments, all or nothing:
    with any unknown or ambiguous entry no Basket is created (`basket` null)."""
    with _write_errors():
        result = basket_import_service.import_as_new_basket(
            db, current_user.id, request.name, request.description, request.text
        )
    return _import_response(result)


#: A Basket Index is always read from a start (its members' whole stored
#: history would be decades); the levels are chained from just before it.
START_DATE = Query(description="First day of the Basket Index; its levels are chained from just before it")


# Declared before /{basket_id} so "index" is never parsed as a Basket id.
@router.get("/index", response_model=BulkMarketDataResponse)
def get_bulk_basket_indexes(
    start_date: date = START_DATE,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> JSONResponse:
    """Every visible Basket's index in one call, for the ranking page.

    Same columnar shape as POST /api/market-data/bulk, keyed by Basket id.
    Built as a plain JSONResponse so nothing is re-validated per value;
    `response_model` documents the shape.
    """
    indexes = basket_service.get_visible_basket_indexes(db, current_user.id, start_date)
    data = {str(basket_id): _columnar(series) for basket_id, series in indexes.items()}
    return JSONResponse({"data": data, "errors": {}})


@router.get("/{basket_id}", response_model=BasketSchema)
def get_basket(
    basket_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> BasketSchema:
    try:
        return _schema(basket_service.get_visible_basket(db, current_user.id, basket_id))
    except BasketNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/{basket_id}/index", response_model=CloseSeriesSchema)
def get_basket_index(
    basket_id: int,
    start_date: date = START_DATE,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> JSONResponse:
    """One Basket's Basket Index, as one series of the bulk market-data shape."""
    try:
        series = basket_service.get_basket_index(db, current_user.id, basket_id, start_date)
    except BasketNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    return JSONResponse(_columnar(series))


@router.get("/{basket_id}/members", response_model=BasketMembersResponse)
def get_basket_members(
    basket_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> BasketMembersResponse:
    """A Basket's members, each with the user's Portfolios that currently hold it.

    Held-in comes from the user's own Portfolios only (current Holdings, via
    replay); a Basket the user can't see is 404.
    """
    try:
        members = basket_service.get_members(db, current_user.id, basket_id)
    except BasketNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    held = portfolio_service.portfolios_holding(db, current_user.id, {s for s, _ in members})
    items = [
        BasketMemberSchema(
            symbol=symbol,
            name=name,
            held_in=[HoldingPortfolioSchema(id=p.id, name=p.name) for p in held[symbol]],
        )
        for symbol, name in members
    ]
    return BasketMembersResponse(members=items, count=len(items))


@router.patch("/{basket_id}", response_model=BasketSchema)
def update_basket(
    basket_id: int,
    request: BasketUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> BasketSchema:
    """Rename a Personal Basket, change its description or set or clear its Style."""
    with _write_errors():
        basket = basket_service.update_personal_basket(
            db, current_user.id, basket_id, request.model_dump(exclude_unset=True)
        )
    return _schema(basket)


@router.delete("/{basket_id}", status_code=204)
def delete_basket(
    basket_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Response:
    """Delete a Personal Basket and its memberships (the tickers stay)."""
    with _write_errors():
        basket_service.delete_personal_basket(db, current_user.id, basket_id)
    return Response(status_code=204)


@router.post("/{basket_id}/copy", response_model=BasketSchema, status_code=201)
def copy_basket(
    basket_id: int,
    request: BasketCopyRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> BasketSchema:
    """Copy a visible Basket (typically Curated) into a new Personal one."""
    with _write_errors():
        basket = basket_service.copy_basket(db, current_user.id, basket_id, request.name)
    _members_changed(basket.id)
    return _schema(basket)


@router.post("/{basket_id}/members", response_model=BasketSchema, status_code=201)
def add_member(
    basket_id: int,
    request: BasketMemberAddRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> BasketSchema:
    """Add a member by symbol; an unknown symbol is created and its history loaded."""
    with _write_errors():
        basket = basket_service.add_member(db, current_user.id, basket_id, request.symbol)
    _members_changed(basket.id)
    return _schema(basket)


@router.post("/{basket_id}/import/preview", response_model=BasketImportPreviewResponse)
def preview_basket_import(
    basket_id: int,
    request: BasketImportRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> BasketImportPreviewResponse:
    """Resolve the text's entries against a Personal Basket's members;
    nothing is written."""
    with _write_errors():
        plan = basket_import_service.preview(db, current_user.id, request.text, basket_id)
    return _preview_response(plan)


@router.post("/{basket_id}/import", response_model=BasketImportResponse)
def import_into_basket(
    basket_id: int,
    request: BasketImportRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> BasketImportResponse:
    """Add the text's instruments to a Personal Basket, all or nothing:
    with any unknown or ambiguous entry nothing is added (`basket` null).
    Members it already has are skipped."""
    with _write_errors():
        result = basket_import_service.import_into(db, current_user.id, basket_id, request.text)
    return _import_response(result)


@router.delete("/{basket_id}/members/{symbol}", status_code=204)
def remove_member(
    basket_id: int,
    symbol: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Response:
    """Remove a member from a Personal Basket."""
    with _write_errors():
        basket_service.remove_member(db, current_user.id, basket_id, symbol)
    _members_changed(basket_id)
    return Response(status_code=204)
