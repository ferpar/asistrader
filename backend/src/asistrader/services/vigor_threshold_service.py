"""Vigor Threshold: what a user's Grades compare Vigor against (see GLOSSARY.md).

Set by each user per Portfolio and per Basket: a base (a fixed 50, or the
average Vigor of the Portfolio's Holdings / the Basket's members) and a margin
widening it into a neutral band. No stored row means the default, 50 ± 0. The
Grade itself, and the average, are computed by the frontend from the Vigor it
already has; this only keeps the setting.

A Portfolio's threshold is reachable only by its owner; a Basket's by anyone
who can see the Basket, Curated ones included, since the setting is the user's,
not the Basket's.
"""

from dataclasses import dataclass

from sqlalchemy.orm import Session

from asistrader.models.db import VigorThreshold, VigorThresholdBase
from asistrader.services import basket_service, portfolio_service


@dataclass(frozen=True)
class Threshold:
    base: VigorThresholdBase
    margin: float


DEFAULT = Threshold(base=VigorThresholdBase.FIXED_50, margin=0.0)


def _row(db: Session, user_id: int, *, portfolio_id: int | None = None, basket_id: int | None = None):
    query = db.query(VigorThreshold).filter(VigorThreshold.user_id == user_id)
    if portfolio_id is not None:
        query = query.filter(VigorThreshold.portfolio_id == portfolio_id)
    else:
        query = query.filter(VigorThreshold.basket_id == basket_id)
    return query.first()


def _threshold(row: VigorThreshold | None) -> Threshold:
    if row is None:
        return DEFAULT
    return Threshold(base=VigorThresholdBase(row.base), margin=row.margin)


def _set(db: Session, user_id: int, threshold: Threshold, **scope: int) -> Threshold:
    row = _row(db, user_id, **scope)
    if row is None:
        row = VigorThreshold(user_id=user_id, **scope)
        db.add(row)
    row.base = threshold.base.value
    row.margin = threshold.margin
    db.commit()
    return _threshold(row)


def get_portfolio_threshold(db: Session, user_id: int, portfolio_id: int) -> Threshold:
    """Raises PortfolioNotFoundError if the Portfolio isn't the user's."""
    portfolio_service.get_portfolio(db, user_id, portfolio_id)
    return _threshold(_row(db, user_id, portfolio_id=portfolio_id))


def set_portfolio_threshold(
    db: Session, user_id: int, portfolio_id: int, threshold: Threshold
) -> Threshold:
    """Raises PortfolioNotFoundError if the Portfolio isn't the user's."""
    portfolio_service.get_portfolio(db, user_id, portfolio_id)
    return _set(db, user_id, threshold, portfolio_id=portfolio_id)


def get_basket_threshold(db: Session, user_id: int, basket_id: int) -> Threshold:
    """Raises BasketNotFoundError if the user can't see the Basket."""
    basket_service.get_visible_basket(db, user_id, basket_id)
    return _threshold(_row(db, user_id, basket_id=basket_id))


def set_basket_threshold(
    db: Session, user_id: int, basket_id: int, threshold: Threshold
) -> Threshold:
    """Raises BasketNotFoundError if the user can't see the Basket."""
    basket_service.get_visible_basket(db, user_id, basket_id)
    return _set(db, user_id, threshold, basket_id=basket_id)
