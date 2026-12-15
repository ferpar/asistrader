"""Yahoo Bars adapter: AsisTrader's own tables.

The bars are what the request-driven yfinance sync stored (finished sessions
only, restated on every new split or dividend, ADR 0002); reading never
reaches Yahoo. An instrument's bars live in `market_data`; a benchmark's
(an index Instrument) in `benchmark_market_data`, which has no adjusted
close: an index has no splits or dividends, so its close stands in for it.

Each read is one query per table, whatever the number of symbols.
"""

from collections.abc import Sequence
from datetime import date

from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from asistrader.market_data.bars.port import Bar, Bars, CloseSeries, DateBounds
from asistrader.models.db import Benchmark, BenchmarkMarketData, MarketData, Ticker


def _in_range(stmt, column, start: date | None, end: date | None):
    if start is not None:
        stmt = stmt.where(column >= start)
    if end is not None:
        stmt = stmt.where(column <= end)
    return stmt


class YahooBars(Bars):
    """Bars read from the `market_data` and `benchmark_market_data` tables,
    through the caller's session."""

    def __init__(self, db: Session | None = None) -> None:
        self._db = db

    @property
    def _session(self) -> Session:
        if self._db is None:
            raise RuntimeError("YahooBars reads AsisTrader's tables: bind it to a session")
        return self._db

    def _split_by_table(self, symbols: Sequence[str]) -> tuple[list[str], list[str], list[str]]:
        """(requested, instrument symbols, index symbols), upper-cased.

        An index Instrument is a benchmark that isn't also a ticker: a symbol
        in both is read from the ticker's bars.
        """
        requested = list(dict.fromkeys(s.upper() for s in symbols))
        if not requested:
            return [], [], []
        indexes = set(
            self._session.scalars(
                select(Benchmark.symbol).where(
                    Benchmark.symbol.in_(requested),
                    ~exists().where(Ticker.symbol == Benchmark.symbol),
                )
            )
        )
        instruments = [s for s in requested if s not in indexes]
        return requested, instruments, [s for s in requested if s in indexes]

    def get_closes(
        self,
        symbols: Sequence[str],
        start: date | None = None,
        end: date | None = None,
    ) -> dict[str, CloseSeries]:
        """One query over just the close columns, gathered into parallel lists
        per symbol rather than one object per row: the radar reads every
        ticker at once, and the per-row path was the backend's heaviest
        request (~100MB peak, see scripts/profile_memory.py). Rows without a
        close are skipped."""
        requested, instruments, indexes = self._split_by_table(symbols)
        columns: dict[str, tuple[list[date], list[float], list[float | None]]] = {
            s: ([], [], []) for s in requested
        }
        if instruments:
            rows = self._session.execute(
                _in_range(
                    select(MarketData.ticker, MarketData.date, MarketData.close, MarketData.adj_close)
                    .where(MarketData.ticker.in_(instruments), MarketData.close.isnot(None))
                    .order_by(MarketData.ticker, MarketData.date),
                    MarketData.date,
                    start,
                    end,
                )
            )
            for symbol, day, close, adj_close in rows:
                dates, closes, adj_closes = columns[symbol]
                dates.append(day)
                closes.append(close)
                adj_closes.append(adj_close)
        if indexes:
            rows = self._session.execute(
                _in_range(
                    select(BenchmarkMarketData.benchmark, BenchmarkMarketData.date, BenchmarkMarketData.close)
                    .where(
                        BenchmarkMarketData.benchmark.in_(indexes),
                        BenchmarkMarketData.close.isnot(None),
                    )
                    .order_by(BenchmarkMarketData.benchmark, BenchmarkMarketData.date),
                    BenchmarkMarketData.date,
                    start,
                    end,
                )
            )
            for symbol, day, close in rows:
                dates, closes, adj_closes = columns[symbol]
                dates.append(day)
                closes.append(close)
                adj_closes.append(close)
        return {
            s: CloseSeries(tuple(dates), tuple(closes), tuple(adj_closes))
            for s, (dates, closes, adj_closes) in columns.items()
        }

    def get_bars(
        self,
        symbols: Sequence[str],
        start: date | None = None,
        end: date | None = None,
    ) -> dict[str, list[Bar]]:
        requested, instruments, indexes = self._split_by_table(symbols)
        out: dict[str, list[Bar]] = {s: [] for s in requested}
        if instruments:
            rows = self._session.execute(
                _in_range(
                    select(
                        MarketData.ticker,
                        MarketData.date,
                        MarketData.open,
                        MarketData.high,
                        MarketData.low,
                        MarketData.close,
                        MarketData.adj_close,
                        MarketData.volume,
                    )
                    .where(MarketData.ticker.in_(instruments))
                    .order_by(MarketData.ticker, MarketData.date),
                    MarketData.date,
                    start,
                    end,
                )
            )
            for symbol, day, open_, high, low, close, adj_close, volume in rows:
                out[symbol].append(Bar(day, open_, high, low, close, adj_close, volume))
        if indexes:
            rows = self._session.execute(
                _in_range(
                    select(
                        BenchmarkMarketData.benchmark,
                        BenchmarkMarketData.date,
                        BenchmarkMarketData.open,
                        BenchmarkMarketData.high,
                        BenchmarkMarketData.low,
                        BenchmarkMarketData.close,
                        BenchmarkMarketData.volume,
                    )
                    .where(BenchmarkMarketData.benchmark.in_(indexes))
                    .order_by(BenchmarkMarketData.benchmark, BenchmarkMarketData.date),
                    BenchmarkMarketData.date,
                    start,
                    end,
                )
            )
            for symbol, day, open_, high, low, close, volume in rows:
                out[symbol].append(Bar(day, open_, high, low, close, close, volume))
        return out

    def get_bars_before(self, symbols: Sequence[str], day: date) -> dict[str, Bar | None]:
        """One query per table: each symbol's latest date before `day`,
        joined back to its row."""
        requested, instruments, indexes = self._split_by_table(symbols)
        out: dict[str, Bar | None] = {s: None for s in requested}
        if instruments:
            latest = (
                select(MarketData.ticker, func.max(MarketData.date).label("date"))
                .where(MarketData.ticker.in_(instruments), MarketData.date < day)
                .group_by(MarketData.ticker)
                .subquery()
            )
            rows = self._session.execute(
                select(
                    MarketData.ticker,
                    MarketData.date,
                    MarketData.open,
                    MarketData.high,
                    MarketData.low,
                    MarketData.close,
                    MarketData.adj_close,
                    MarketData.volume,
                ).join(
                    latest,
                    (MarketData.ticker == latest.c.ticker) & (MarketData.date == latest.c.date),
                )
            )
            for symbol, day_, open_, high, low, close, adj_close, volume in rows:
                out[symbol] = Bar(day_, open_, high, low, close, adj_close, volume)
        if indexes:
            latest = (
                select(BenchmarkMarketData.benchmark, func.max(BenchmarkMarketData.date).label("date"))
                .where(BenchmarkMarketData.benchmark.in_(indexes), BenchmarkMarketData.date < day)
                .group_by(BenchmarkMarketData.benchmark)
                .subquery()
            )
            rows = self._session.execute(
                select(
                    BenchmarkMarketData.benchmark,
                    BenchmarkMarketData.date,
                    BenchmarkMarketData.open,
                    BenchmarkMarketData.high,
                    BenchmarkMarketData.low,
                    BenchmarkMarketData.close,
                    BenchmarkMarketData.volume,
                ).join(
                    latest,
                    (BenchmarkMarketData.benchmark == latest.c.benchmark)
                    & (BenchmarkMarketData.date == latest.c.date),
                )
            )
            for symbol, day_, open_, high, low, close, volume in rows:
                out[symbol] = Bar(day_, open_, high, low, close, close, volume)
        return out

    def get_bounds(self, symbols: Sequence[str]) -> dict[str, DateBounds]:
        requested, instruments, indexes = self._split_by_table(symbols)
        out = {s: DateBounds() for s in requested}
        if instruments:
            rows = self._session.execute(
                select(MarketData.ticker, func.min(MarketData.date), func.max(MarketData.date))
                .where(MarketData.ticker.in_(instruments))
                .group_by(MarketData.ticker)
            )
            for symbol, earliest, latest in rows:
                out[symbol] = DateBounds(earliest, latest)
        if indexes:
            rows = self._session.execute(
                select(
                    BenchmarkMarketData.benchmark,
                    func.min(BenchmarkMarketData.date),
                    func.max(BenchmarkMarketData.date),
                )
                .where(BenchmarkMarketData.benchmark.in_(indexes))
                .group_by(BenchmarkMarketData.benchmark)
            )
            for symbol, earliest, latest in rows:
                out[symbol] = DateBounds(earliest, latest)
        return out
