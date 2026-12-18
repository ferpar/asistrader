"""Conviction API endpoints.

A user's own -2..+2 rating of an instrument, kept as dated entries. Every
endpoint is scoped to the authenticated user: another user's Conviction is
never visible.
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from asistrader.auth.dependencies import get_current_user
from asistrader.db.database import get_db
from asistrader.models.db import User
from asistrader.models.schemas import (
    ConvictionEntrySchema,
    ConvictionListResponse,
    ConvictionResponse,
    ConvictionSchema,
    ConvictionSetRequest,
)
from asistrader.services.conviction_service import (
    ConvictionHistory,
    ConvictionTickerNotFoundError,
    list_convictions,
    set_conviction,
)

router = APIRouter(prefix="/api/convictions", tags=["convictions"])


def _schema(conviction: ConvictionHistory) -> ConvictionSchema:
    return ConvictionSchema(
        symbol=conviction.symbol,
        value=conviction.value,
        set_at=conviction.set_at,
        history=[ConvictionEntrySchema(value=e.value, set_at=e.set_at) for e in conviction.history],
    )


@router.get("", response_model=ConvictionListResponse)
def get_convictions(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ConvictionListResponse:
    """The current user's Conviction about every instrument they have rated."""
    return ConvictionListResponse(
        convictions=[_schema(c) for c in list_convictions(db, current_user.id)]
    )


@router.put("/{symbol}", response_model=ConvictionResponse)
def put_conviction(
    symbol: str,
    request: ConvictionSetRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ConvictionResponse:
    """Set the current user's Conviction about an instrument (-2..+2), or clear
    it with null. Each change is kept as a dated entry."""
    try:
        conviction = set_conviction(db, current_user.id, symbol, request.value)
    except ConvictionTickerNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    return ConvictionResponse(conviction=_schema(conviction))
