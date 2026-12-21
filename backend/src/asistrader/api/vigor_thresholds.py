"""Vigor Threshold API endpoints.

The current user's Vigor Threshold for a Portfolio or a Basket (see
GLOSSARY.md). A Portfolio's is reachable only by its owner; a Basket's by
anyone who can see it, Curated Baskets included, since the setting belongs to
the user. Another user's Portfolio or Personal Basket answers 404.
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from asistrader.auth.dependencies import get_current_user
from asistrader.db.database import get_db
from asistrader.models.db import User, VigorThresholdBase
from asistrader.models.schemas import VigorThresholdSchema
from asistrader.services import vigor_threshold_service
from asistrader.services.basket_service import BasketNotFoundError
from asistrader.services.portfolio_service import PortfolioNotFoundError
from asistrader.services.vigor_threshold_service import Threshold

router = APIRouter(tags=["vigor-thresholds"])


def _schema(threshold: Threshold) -> VigorThresholdSchema:
    return VigorThresholdSchema(base=threshold.base.value, margin=threshold.margin)


def _threshold(request: VigorThresholdSchema) -> Threshold:
    return Threshold(base=VigorThresholdBase(request.base), margin=request.margin)


@router.get("/api/portfolios/{portfolio_id}/vigor-threshold", response_model=VigorThresholdSchema)
def get_portfolio_threshold(
    portfolio_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> VigorThresholdSchema:
    try:
        return _schema(
            vigor_threshold_service.get_portfolio_threshold(db, current_user.id, portfolio_id)
        )
    except PortfolioNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.put("/api/portfolios/{portfolio_id}/vigor-threshold", response_model=VigorThresholdSchema)
def put_portfolio_threshold(
    portfolio_id: int,
    request: VigorThresholdSchema,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> VigorThresholdSchema:
    try:
        return _schema(
            vigor_threshold_service.set_portfolio_threshold(
                db, current_user.id, portfolio_id, _threshold(request)
            )
        )
    except PortfolioNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/api/baskets/{basket_id}/vigor-threshold", response_model=VigorThresholdSchema)
def get_basket_threshold(
    basket_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> VigorThresholdSchema:
    try:
        return _schema(
            vigor_threshold_service.get_basket_threshold(db, current_user.id, basket_id)
        )
    except BasketNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.put("/api/baskets/{basket_id}/vigor-threshold", response_model=VigorThresholdSchema)
def put_basket_threshold(
    basket_id: int,
    request: VigorThresholdSchema,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> VigorThresholdSchema:
    try:
        return _schema(
            vigor_threshold_service.set_basket_threshold(
                db, current_user.id, basket_id, _threshold(request)
            )
        )
    except BasketNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
