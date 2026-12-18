"""Vigor endpoint: the absolute 0–100 technical score of instruments (ADR 0006)."""

from dataclasses import asdict

from fastapi import APIRouter, Depends

from asistrader import market_data
from asistrader.auth.dependencies import get_current_user
from asistrader.market_data import Bars
from asistrader.models.schemas import VigorRequest, VigorResponse, VigorSchema
from asistrader.services.vigor import instrument_vigor

router = APIRouter(
    prefix="/api/vigor",
    tags=["vigor"],
    dependencies=[Depends(get_current_user)],
)


@router.post("", response_model=VigorResponse)
def get_vigor(request: VigorRequest, bars: Bars = Depends(market_data.get_bars)) -> VigorResponse:
    """Today's Vigor of each Symbol, with its per-metric breakdown.

    Each Symbol is scored from its own stored adjusted closes, so its Vigor
    doesn't depend on what else is requested. A Symbol without enough closes
    for any metric gets a null score. Reads only what is stored: sync first.
    """
    scored = instrument_vigor(bars, request.symbols)
    return VigorResponse(
        data={
            symbol: VigorSchema(
                score=result.vigor.score,
                as_of=result.as_of,
                metrics=[asdict(m) for m in result.vigor.metrics],
            )
            for symbol in request.symbols
            for result in [scored[symbol.upper()]]
        }
    )
