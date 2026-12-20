"""Vigor endpoints: the absolute 0–100 technical score (ADR 0006) of
instruments and Benchmarks, Baskets and Portfolios, today and as a ranked
daily history."""

from dataclasses import asdict
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from asistrader import market_data
from asistrader.auth.dependencies import get_current_user
from asistrader.db.database import get_db
from asistrader.market_data import Bars
from asistrader.models.db import User
from asistrader.models.schemas import (
    VigorHistoryResponse,
    VigorHistorySeriesSchema,
    VigorRequest,
    VigorResponse,
    VigorSchema,
)
from asistrader.services.portfolio_computation_service import PortfolioReplayError
from asistrader.services.portfolio_service import PortfolioNotFoundError
from asistrader.services.vigor import SeriesVigor, basket_vigor, instrument_vigor, portfolio_vigor
from asistrader.services.vigor import history

router = APIRouter(
    prefix="/api/vigor",
    tags=["vigor"],
    dependencies=[Depends(get_current_user)],
)


def _schema(result: SeriesVigor) -> VigorSchema:
    return VigorSchema(
        score=result.vigor.score,
        as_of=result.as_of,
        metrics=[asdict(m) for m in result.vigor.metrics],
    )


@router.post("", response_model=VigorResponse)
def get_vigor(request: VigorRequest, bars: Bars = Depends(market_data.get_bars)) -> VigorResponse:
    """Today's Vigor of each Symbol, an instrument or a Benchmark, with its
    per-metric breakdown.

    Each Symbol is scored from its own stored adjusted closes (a Benchmark's
    close), so its Vigor doesn't depend on what else is requested. A Symbol
    without enough closes for any metric gets a null score. Reads only what
    is stored: sync first.
    """
    scored = instrument_vigor(bars, request.symbols)
    return VigorResponse(data={s: _schema(scored[s.upper()]) for s in request.symbols})


@router.get("/baskets", response_model=VigorResponse)
def get_basket_vigor(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> VigorResponse:
    """Today's Vigor of every visible Basket, on its Basket Index, keyed by
    Basket id."""
    scored = basket_vigor(db, current_user.id)
    return VigorResponse(data={str(basket_id): _schema(r) for basket_id, r in scored.items()})


@router.get("/portfolios/{portfolio_id}", response_model=VigorSchema)
def get_portfolio_vigor(
    portfolio_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> VigorSchema:
    """Today's Vigor of one of the user's Portfolios, on its Performance
    Index."""
    try:
        return _schema(portfolio_vigor(db, current_user.id, portfolio_id))
    except PortfolioNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except PortfolioReplayError as e:
        raise HTTPException(status_code=503, detail=str(e))


# --- History (BCR and TTRR) --------------------------------------------------


def _window(start: date | None, end: date | None) -> tuple[date, date]:
    """[start, end], defaulting to the year ending on the last finished day;
    `end` is capped there (later days have no finished session)."""
    last = history.last_finished_day()
    end = min(end or last, last)
    start = start or end - timedelta(days=history.BACKFILL_DAYS)
    if start > end:
        raise HTTPException(status_code=422, detail="start must be on or before end")
    return start, end


def _history_response(
    db: Session, scope: list[history.ScopeMember], start: date, end: date
) -> VigorHistoryResponse:
    ranked = history.scope_history(db, scope, start, end)
    by_ref = {s.ref: s for s in ranked.series}
    return VigorHistoryResponse(
        start=start,
        end=end,
        dates=ranked.dates,
        series=[
            VigorHistorySeriesSchema(
                kind=member.kind,
                key=member.ref.key,
                name=member.name,
                vigor=by_ref[member.ref].scores,
                rank=by_ref[member.ref].ranks,
                through=by_ref[member.ref].last_day,
                pending=by_ref[member.ref].last_day is None,
            )
            for member in scope
        ],
    )


@router.get("/history/baskets", response_model=VigorHistoryResponse)
def get_basket_history(
    start: date | None = Query(None, description="First day (default: a year before `end`)."),
    end: date | None = Query(None, description="Last day (default and latest: yesterday)."),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> VigorHistoryResponse:
    """BCR: the daily Vigor and rank of every Basket the user can see
    (Curated and their own Personal ones) and every Benchmark, ranked
    together, from the stored Vigor history (ADR 0006). Computes nothing:
    a series the worker hasn't computed yet (a new Basket) is `pending`
    (ADR 0008)."""
    start, end = _window(start, end)
    return _history_response(db, history.basket_scope(db, current_user.id), start, end)


@router.get("/history/portfolios/{portfolio_id}", response_model=VigorHistoryResponse)
def get_holdings_history(
    portfolio_id: int,
    start: date | None = Query(None, description="First day (default: a year before `end`)."),
    end: date | None = Query(None, description="Last day (default and latest: yesterday)."),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> VigorHistoryResponse:
    """TTRR: the daily Vigor and rank of the instruments of one of the
    user's Portfolios' current Holdings, ranked among themselves, from the
    stored Vigor history (ADR 0006). Computes nothing: an instrument the
    worker hasn't computed yet is `pending` (ADR 0008)."""
    start, end = _window(start, end)
    try:
        scope = history.holdings_scope(db, current_user.id, portfolio_id)
    except PortfolioNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except PortfolioReplayError as e:
        raise HTTPException(status_code=503, detail=str(e))
    return _history_response(db, scope, start, end)
