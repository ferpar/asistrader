"""Vigor endpoints: the absolute 0–100 technical score (ADR 0006) of
instruments and Benchmarks, Baskets and Portfolios."""

from dataclasses import asdict

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from asistrader import market_data
from asistrader.auth.dependencies import get_current_user
from asistrader.db.database import get_db
from asistrader.market_data import Bars
from asistrader.models.db import User
from asistrader.models.schemas import VigorRequest, VigorResponse, VigorSchema
from asistrader.services.portfolio_computation_service import PortfolioReplayError
from asistrader.services.portfolio_service import PortfolioNotFoundError
from asistrader.services.vigor import SeriesVigor, basket_vigor, instrument_vigor, portfolio_vigor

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
