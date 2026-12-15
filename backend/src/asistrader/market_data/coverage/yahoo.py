"""Yahoo Coverage adapter: today's request-driven gap sync.

Tracking runs the yfinance sync into AsisTrader's own tables, which the Yahoo
Bars, Splits and FX adapters read:

  * an instrument (anything but a benchmark that isn't also a ticker) gets a
    `tickers` row if it has none, its missing instrument facts filled from
    the Instruments port, and the gaps in its bars from `since` to the last
    finished day fetched, restating its stored range on a new split or
    dividend (ADR 0002) and storing the split events the bars bring;
  * every tracked instrument's history is repaired once (adjusted closes,
    instrument metadata and split events missing from rows stored before
    those were recorded);
  * an index Instrument (a benchmark) gets the gaps in its bars fetched;
  * each requested currency, and each tracked instrument's currency, gets
    the gaps in its `<CCY>USD=X` rates fetched.

Yahoo rate-limits by IP: yfinance raises `YFRateLimitError` ("Too Many
Requests"). That status is reported `throttled`, and once Yahoo throttles,
the rest of the call is reported throttled without asking Yahoo again.

Only finished daily bars are stored (`yahoo_sync.finished_bars`). Gap
detection makes tracking data that is already current a few bounds queries.

The sync itself lives in `market_data.yahoo_sync` (`tickers`, `benchmarks`,
`fx`), shared with Yahoo mode's maintenance operations.
"""

import logging
from collections.abc import Callable, Sequence
from datetime import date

from sqlalchemy import exists, select
from sqlalchemy.orm import Session
from yfinance.exceptions import YFRateLimitError

from asistrader.market_data.coverage.port import Coverage, CoverageReport, TrackStatus
from asistrader.market_data.fx.port import ANCHOR, normalize_currency
from asistrader.models.db import Benchmark, Ticker

logger = logging.getLogger(__name__)


def _failure(e: Exception) -> TrackStatus:
    return TrackStatus(
        error=str(e) or type(e).__name__, throttled=isinstance(e, YFRateLimitError)
    )


class _Throttle:
    """Within one `track` call: once Yahoo throttles, report the rest
    throttled instead of asking it again."""

    def __init__(self) -> None:
        self._first: TrackStatus | None = None

    @property
    def hit(self) -> bool:
        return self._first is not None

    def attempt(self, track: Callable[[str, date], TrackStatus], key: str, since: date) -> TrackStatus:
        if self._first is not None:
            return TrackStatus(error=f"not tried: {self._first.error}", throttled=True)
        status = track(key, since)
        if status.throttled:
            self._first = status
        return status


class YahooCoverage(Coverage):
    """Tracking through the caller's session: fetches from yfinance and writes
    AsisTrader's market-data tables."""

    def __init__(self, db: Session | None = None) -> None:
        self._db = db

    @property
    def _session(self) -> Session:
        if self._db is None:
            raise RuntimeError("YahooCoverage writes AsisTrader's tables: bind it to a session")
        return self._db

    def track(
        self, symbols: Sequence[str], currencies: Sequence[str], since: date
    ) -> CoverageReport:
        requested = list(dict.fromkeys(s.upper() for s in symbols))
        indexes = self._indexes(requested)
        instruments = [s for s in requested if s not in indexes]

        throttle = _Throttle()
        status: dict[str, TrackStatus] = {}
        for symbol in instruments:
            status[symbol] = throttle.attempt(self._track_instrument, symbol, since)
        if instruments and not throttle.hit:
            self._repair_history(instruments)
        for symbol in indexes:
            status[symbol] = throttle.attempt(self._track_index, symbol, since)

        involved = list(dict.fromkeys([*currencies, *self._currencies_of(instruments)]))
        return CoverageReport(
            symbols={s: status[s] for s in requested},
            currencies={
                c: (
                    TrackStatus()
                    if normalize_currency(c)[0] == ANCHOR
                    else throttle.attempt(self._track_currency, c, since)
                )
                for c in involved
            },
        )

    # The sync modules import services (Instrument facts, benchmarks) that
    # import the market-data port, which imports this module: import them
    # when tracking, not when this module loads.

    def _track_instrument(self, symbol: str, since: date) -> TrackStatus:
        from asistrader.market_data.yahoo_sync import tickers

        db = self._session
        try:
            ticker = tickers.ensure_ticker_exists(db, symbol)
            tickers.backfill_ticker_metadata(db, ticker)
            result = tickers.sync_ticker(db, symbol, since)
        except Exception as e:
            return _failure(e)
        return TrackStatus(stored=result["fetched"])

    def _repair_history(self, symbols: list[str]) -> None:
        """Best effort: a ticker whose repair fails stays unrepaired and is
        tried again the next time it is tracked."""
        from asistrader.market_data.yahoo_sync import tickers

        try:
            result = tickers.repair_ticker_history(self._session, symbols)
        except Exception:
            logger.warning("History repair failed for %s", symbols, exc_info=True)
            return
        for symbol, reason in result["errors"].items():
            logger.warning("History repair failed for %s: %s", symbol, reason)

    def _track_index(self, symbol: str, since: date) -> TrackStatus:
        from asistrader.market_data.yahoo_sync import benchmarks

        try:
            result = benchmarks.sync_benchmark(self._session, symbol, since)
        except Exception as e:
            return _failure(e)
        return TrackStatus(stored=result["fetched"])

    def _track_currency(self, currency: str, since: date) -> TrackStatus:
        from asistrader.market_data.yahoo_sync import fx

        try:
            result = fx.sync_fx_pair(self._session, currency, since)
        except Exception as e:
            return _failure(e)
        return TrackStatus(stored=result["fetched"])

    def _indexes(self, symbols: list[str]) -> set[str]:
        """The symbols that are index Instruments: benchmarks that aren't also
        tickers, whose bars live in `benchmark_market_data` (as `YahooBars`
        reads them)."""
        if not symbols:
            return set()
        return set(
            self._session.scalars(
                select(Benchmark.symbol).where(
                    Benchmark.symbol.in_(symbols),
                    ~exists().where(Ticker.symbol == Benchmark.symbol),
                )
            )
        )

    def _currencies_of(self, symbols: list[str]) -> list[str]:
        """The tracked instruments' currencies, as their facts now say."""
        if not symbols:
            return []
        rows = self._session.scalars(
            select(Ticker.currency).where(Ticker.symbol.in_(symbols), Ticker.currency.isnot(None))
        )
        return sorted({c for c in rows if c})
