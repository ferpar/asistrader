"""The session of a Buy or Sell (#134): what the market did on its date, to
check the price the user entered against.

A Transaction's session is its ticker's last stored bar on or before its date
(a weekend's is the Friday before). Stored bars are split-adjusted (ADR 0002)
while a Transaction keeps the price the broker reported, so the session's
prices are given in the basis of that date: multiplied by the ratios of the
splits after it, the same factor the Portfolio replay applies to the units.

These are facts only. Whether an entered price looks wrong is the frontend's
rule (`domain/portfolio/priceCheck.ts`).
"""

import logging
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy.orm import Session

from asistrader import market_data
from asistrader.market_data.bars import BarsUnavailableError
from asistrader.market_data.fx import FxRateUnavailable, FxUnavailableError
from asistrader.market_data.splits import SplitsUnavailableError
from asistrader.models.db import Portfolio, PortfolioTransaction, Ticker

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SessionPrices:
    """One session's close, low and high in the basis of the day asked
    about. A value the source doesn't have is None."""

    date: date
    close: float | None
    low: float | None
    high: float | None


def sessions_on(
    db: Session, wanted: Iterable[tuple[str, date]]
) -> dict[tuple[str, date], SessionPrices | None]:
    """The session of each (symbol, day): None where the symbol has no bar on
    or before the day. Keyed by the upper-cased symbol. One Bars read per
    distinct day and one Splits read in all.

    Raises `BarsUnavailableError` or `SplitsUnavailableError` when the market
    data can't be asked.
    """
    by_day: dict[date, set[str]] = defaultdict(set)
    for symbol, day in wanted:
        by_day[day].add(symbol.upper())
    if not by_day:
        return {}
    symbols = sorted(set().union(*by_day.values()))
    splits = market_data.splits(db).get_splits(symbols)
    bars = market_data.bars(db)

    result: dict[tuple[str, date], SessionPrices | None] = {}
    for day, day_symbols in by_day.items():
        before = bars.get_bars_before(sorted(day_symbols), day + timedelta(days=1))
        for symbol in day_symbols:
            bar = before.get(symbol)
            if bar is None:
                result[(symbol, day)] = None
                continue
            factor = 1.0
            for split in splits.get(symbol, ()):
                if split.date > day:
                    factor *= float(split.ratio)

            def scaled(value: float | None) -> float | None:
                return None if value is None else value * factor

            result[(symbol, day)] = SessionPrices(
                date=bar.date, close=scaled(bar.close), low=scaled(bar.low), high=scaled(bar.high)
            )
    return result


def transaction_sessions(
    db: Session, transactions: Iterable[PortfolioTransaction]
) -> dict[int, SessionPrices | None]:
    """The session of each Buy or Sell, by Transaction id. When the market
    data can't be asked, none (logged): a list of Transactions never fails
    for want of them."""
    trades = [tx for tx in transactions if tx.ticker is not None]
    try:
        sessions = sessions_on(db, ((tx.ticker, tx.date) for tx in trades))
    except (BarsUnavailableError, SplitsUnavailableError):
        logger.warning("No sessions for the Transactions: market data unavailable", exc_info=True)
        return {}
    return {tx.id: sessions.get((tx.ticker.upper(), tx.date)) for tx in trades}


def fx_rate_on(db: Session, ticker: str, portfolio: Portfolio, day: date) -> float | None:
    """The stored rate converting one unit of `ticker`'s currency into the
    Portfolio's on `day` (the rate a Transaction without an entered FX rate
    is replayed at), or None when the ticker is unknown or no rate is
    stored."""
    currency = db.query(Ticker.currency).filter(Ticker.symbol == ticker.upper()).scalar()
    if currency is None:
        return None
    if currency == portfolio.currency:
        return 1.0
    try:
        table = market_data.fx(db).rate_table(sorted({currency, portfolio.currency}), day, day)
        return table.convert(1.0, currency, portfolio.currency, day)
    except (FxUnavailableError, FxRateUnavailable):
        return None
