"""Yahoo Splits adapter: AsisTrader's `ticker_splits` table.

The sync stores the split events in the bars it fetches from yfinance
(`market_data.yahoo_sync.tickers.store_splits`); reading never reaches Yahoo.
"""

from collections.abc import Sequence
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from asistrader.market_data.splits.port import Split, Splits
from asistrader.models.db import TickerSplit


class YahooSplits(Splits):
    """Splits read from the `ticker_splits` table through the caller's
    session, in one query whatever the number of symbols."""

    def __init__(self, db: Session | None = None) -> None:
        self._db = db

    def get_splits(self, symbols: Sequence[str]) -> dict[str, tuple[Split, ...]]:
        if self._db is None:
            raise RuntimeError("YahooSplits reads AsisTrader's tables: bind it to a session")
        requested = list(dict.fromkeys(s.upper() for s in symbols))
        found: dict[str, list[Split]] = {s: [] for s in requested}
        if requested:
            rows = self._db.execute(
                select(TickerSplit.ticker, TickerSplit.date, TickerSplit.ratio)
                .where(TickerSplit.ticker.in_(requested))
                .order_by(TickerSplit.ticker, TickerSplit.date)
            )
            for symbol, day, ratio in rows:
                found[symbol].append(Split(day, Decimal(ratio)))
        return {s: tuple(splits) for s, splits in found.items()}
