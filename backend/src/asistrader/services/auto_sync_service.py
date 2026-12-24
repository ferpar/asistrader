"""Bundled auto-sync of user-relevant external data.

Hook target: /api/auth/bootstrap-sync, called once per session start by the
frontend's AuthContext. Every stage tracks its data through the market-data
port's Coverage capability (`track`), which makes this cheap in steady state:
tracking data that is already current stores nothing.
"""

import logging
from datetime import date, timedelta

from sqlalchemy import func
from sqlalchemy.orm import Session

from asistrader.models.db import (
    FundEvent,
    Portfolio,
    PortfolioTransaction,
    Trade,
)
from asistrader.services import (
    basket_service,
    benchmark_service,
    coverage_service,
    fx_service,
)


logger = logging.getLogger(__name__)


# Default lookback when a user has no events / trades on file yet.
DEFAULT_LOOKBACK_DAYS = 365

# See fx_service.EARLIEST_DATE_BUFFER_DAYS — same rationale.
EARLIEST_DATE_BUFFER_DAYS = 14


def _user_ticker_symbols(db: Session, user_id: int) -> list[str]:
    """Tickers the user trades plus tickers in any of their Portfolios."""
    trade_rows = (
        db.query(Trade.ticker)
        .filter(Trade.user_id == user_id, Trade.ticker.isnot(None))
        .distinct()
        .all()
    )
    portfolio_rows = (
        db.query(PortfolioTransaction.ticker)
        .join(Portfolio, Portfolio.id == PortfolioTransaction.portfolio_id)
        .filter(Portfolio.user_id == user_id, Portfolio.simulated.is_(False))
        .distinct()
        .all()
    )
    return sorted({row[0] for row in (*trade_rows, *portfolio_rows) if row[0]})


def _user_oldest_date(db: Session, user_id: int) -> date:
    """Earliest event/trade date the user has, padded backward by
    EARLIEST_DATE_BUFFER_DAYS so the FX walk-back always has a weekday rate
    available even when the earliest event is on a weekend/holiday."""
    earliest_event = (
        db.query(func.min(FundEvent.event_date))
        .filter(FundEvent.user_id == user_id)
        .scalar()
    )
    earliest_trade = (
        db.query(func.min(Trade.date_planned))
        .filter(Trade.user_id == user_id)
        .scalar()
    )
    earliest_transaction = (
        db.query(func.min(PortfolioTransaction.date))
        .join(Portfolio, Portfolio.id == PortfolioTransaction.portfolio_id)
        .filter(Portfolio.user_id == user_id, Portfolio.simulated.is_(False))
        .scalar()
    )
    candidates = [
        d
        for d in (earliest_event, earliest_trade, earliest_transaction)
        if d is not None
    ]
    if candidates:
        return min(candidates) - timedelta(days=EARLIEST_DATE_BUFFER_DAYS)
    return date.today() - timedelta(days=DEFAULT_LOOKBACK_DAYS)


def _visible_basket_members(db: Session, user_id: int) -> list[str]:
    """Members of every Basket the user can see (Curated + their Personal)."""
    return sorted(
        {m.ticker for b in basket_service.get_visible_baskets(db, user_id) for m in b.members}
    )


def ensure_user_data_fresh(db: Session, user_id: int) -> dict:
    """Best-effort tracking of the user's FX rates, ticker market data,
    Basket members and benchmark market data.

    Each stage is wrapped individually so a single failure (e.g. yfinance
    flake) doesn't poison the others. Returns a summary keyed by stage:
        {"fx": {...}, "tickers": {...}, "basket_members": {...},
         "benchmarks": {...}, "errors": {...}}

    Basket members are tracked over the radar window
    (`basket_service.MEMBER_HISTORY_DAYS`), so the Basket ranking and its
    Momentum Scores are current.

    Tracking also repairs, once, the history of tickers stored before
    adjusted closes, instrument metadata and split events were recorded (in
    Yahoo mode; see `market_data.coverage.yahoo`).

    Idempotent: tracking data that is already current stores nothing — at
    most a few DB bounds queries.
    """
    summary: dict = {
        "fx": None,
        "tickers": None,
        "basket_members": None,
        "benchmarks": None,
        "errors": {},
    }
    since_date = _user_oldest_date(db, user_id)

    try:
        summary["fx"] = fx_service.ensure_rates_for_user(db, user_id)
    except Exception as e:
        logger.warning("Auto-sync: FX failed for user %s: %s", user_id, e)
        summary["errors"]["fx"] = str(e)

    try:
        symbols = _user_ticker_symbols(db, user_id)
        if symbols:
            summary["tickers"] = coverage_service.track_symbols(db, symbols, since_date)
    except Exception as e:
        logger.warning("Auto-sync: tickers failed for user %s: %s", user_id, e)
        summary["errors"]["tickers"] = str(e)

    try:
        members = _visible_basket_members(db, user_id)
        if members:
            radar_start = date.today() - timedelta(days=basket_service.MEMBER_HISTORY_DAYS)
            summary["basket_members"] = coverage_service.track_symbols(db, members, radar_start)
    except Exception as e:
        logger.warning("Auto-sync: Basket members failed for user %s: %s", user_id, e)
        summary["errors"]["basket_members"] = str(e)

    try:
        summary["benchmarks"] = benchmark_service.track_benchmarks(db, since_date)
    except Exception as e:
        logger.warning("Auto-sync: benchmarks failed for user %s: %s", user_id, e)
        summary["errors"]["benchmarks"] = str(e)

    return summary
