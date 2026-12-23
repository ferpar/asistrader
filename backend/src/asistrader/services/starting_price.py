"""The price a new Trade, Transaction or strategy draft starts from (#142).

That is the Symbol's stored Quote, with the time it was taken; or, when it
has none yet (an instrument just added, or one Tickbase has only just started
tracking: its first Quote is queued and arrives within seconds), its Last
Close, the close of its latest finished session, with that session's date
(GLOSSARY: Quote, Last Close; ADR 0010).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Literal

from sqlalchemy.orm import Session

from asistrader import market_data
from asistrader.market_data.bars import BarsUnavailableError
from asistrader.models.db import Ticker

logger = logging.getLogger(__name__)

QUOTE = "quote"
LAST_CLOSE = "last_close"


@dataclass(frozen=True)
class StartingPrice:
    """A price to start from and what it is.

    `kind` is `quote` (then `as_of` is when it was taken, UTC, or None when
    the source didn't say) or `last_close` (then `close_date` is its
    session's date). `currency` is the Quote's, or for a Last Close the
    ticker's stored currency; None when unknown.
    """

    kind: Literal["quote", "last_close"]
    price: float
    currency: str | None
    as_of: datetime | None = None
    close_date: date | None = None


def starting_price(db: Session, symbol: str) -> StartingPrice | None:
    """`symbol`'s stored Quote, else its Last Close; None when it has
    neither, or its bars can't be read right now (a form then starts empty,
    as it does without a price)."""
    symbol = symbol.upper()
    quote = market_data.quotes(db).get_quote(symbol)
    if quote is not None and quote.price and quote.price > 0:
        return StartingPrice(QUOTE, quote.price, quote.currency, as_of=quote.as_of)
    return last_close(db, symbol)


def last_close(db: Session, symbol: str) -> StartingPrice | None:
    """`symbol`'s Last Close: its newest stored bar's close (stored bars are
    finished sessions only), with that bar's date. None without one."""
    symbol = symbol.upper()
    # The day after today in UTC, whatever the server's zone: no finished
    # session is dated later, and today's counts once it is stored.
    day = datetime.now(UTC).date() + timedelta(days=1)
    try:
        bar = market_data.bars(db).get_bars_before([symbol], day).get(symbol)
    except BarsUnavailableError:
        logger.warning("No Last Close for %s: market data is unavailable", symbol)
        return None
    if bar is None or not bar.close or bar.close <= 0:
        return None
    ticker = db.get(Ticker, symbol)
    return StartingPrice(
        LAST_CLOSE, bar.close, ticker.currency if ticker else None, close_date=bar.date
    )
