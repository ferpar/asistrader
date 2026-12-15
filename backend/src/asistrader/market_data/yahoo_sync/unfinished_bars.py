"""One-off repair of daily bars stored before their session finished.

Before sync stored finished bars only (`finished_bars`), a sync during market
hours stored that day's bar with a provisional close, and gap detection never
fetched the day again. This re-fetches the most recent days of every ticker,
FX pair and benchmark and overwrites them with Yahoo's final bars, after
deleting any stored bar that is still unfinished (dated today in UTC or
later); the next sync fills those days once they finish.

Idempotent: it only deletes unfinished bars and upserts finished ones, so a
rerun rewrites the same values. Ticker bars go through the sync's restatement
rule (ADR 0002): a window bringing a split not yet stored, or a dividend,
re-fetches and overwrites that ticker's whole stored range.
"""

import time
from datetime import date, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from asistrader.market_data.fx import yahoo as yahoo_fx
from asistrader.market_data.yahoo_sync import benchmarks, finished_bars
from asistrader.market_data.yahoo_sync import fx as fx_sync
from asistrader.market_data.yahoo_sync.history import (
    BULK_HISTORY_CHUNK_DELAY_SECONDS,
    BULK_HISTORY_CHUNK_SIZE,
    fetch_bulk_from_yfinance,
)
from asistrader.market_data.yahoo_sync.tickers import _store_restating
from asistrader.models.db import BenchmarkMarketData, MarketData

# Calendar days re-fetched, ending yesterday: the last few sessions, around a
# weekend or holiday. Older provisional bars are possible too (each mid-session
# sync left one behind), unless a dividend or split restated the range since;
# pass a longer window to rewrite those as well.
REPAIR_WINDOW_DAYS = 7


def _delete_unfinished(db: Session, end: date) -> int:
    """Delete every stored bar dated after `end`. Returns rows deleted."""
    removed = 0
    for model in (MarketData, BenchmarkMarketData):
        removed += db.query(model).filter(model.date > end).delete(synchronize_session=False)
    removed += yahoo_fx.delete_after(db, end)
    db.commit()
    return removed


def _stored_since(db: Session, key: Any, day: Any, start: date) -> dict[str, date]:
    """Earliest stored day of every series (`key`) with a bar on or after `start`.

    The repair re-fetches only days a series already covers: from the later of
    `start` and its earliest stored day.
    """
    rows = db.execute(
        select(key, func.min(day), func.max(day)).group_by(key).order_by(key)
    ).all()
    return {name: earliest for name, earliest, latest in rows if latest >= start}


def _repair_tickers(
    db: Session,
    start: date,
    end: date,
    chunk_size: int,
    delay_between_chunks: float,
) -> tuple[dict[str, int], dict[str, str]]:
    """Re-fetch [start, end] of every ticker with stored bars in that window.

    Tickers are fetched in chunks like force-refresh, to stay under Yahoo's
    rate limit. Bars before a ticker's earliest stored day are not added.
    """
    earliest_of = _stored_since(db, MarketData.ticker, MarketData.date, start)
    symbols = list(earliest_of)

    results: dict[str, int] = {}
    errors: dict[str, str] = {}
    for i in range(0, len(symbols), chunk_size):
        chunk = symbols[i : i + chunk_size]
        try:
            fetched = fetch_bulk_from_yfinance(chunk, start, end)
        except Exception as e:
            for symbol in chunk:
                errors[symbol] = str(e) or type(e).__name__
            continue
        for symbol in chunk:
            df = fetched.get(symbol)
            if df is None:
                results[symbol] = 0
                continue
            earliest = earliest_of[symbol]
            df = df[[(idx.date() if hasattr(idx, "date") else idx) >= earliest for idx in df.index]]
            try:
                results[symbol] = _store_restating(db, symbol, earliest, end, df)
            except Exception as e:
                db.rollback()
                errors[symbol] = str(e) or type(e).__name__
        if i + chunk_size < len(symbols):
            time.sleep(delay_between_chunks)
    return results, errors


def _repair_fx(db: Session, start: date, end: date) -> tuple[dict[str, int], dict[str, str]]:
    """Re-fetch [start, end] of every FX pair with stored rates in that window."""
    results: dict[str, int] = {}
    errors: dict[str, str] = {}
    for currency, earliest in yahoo_fx.stored_since(db, start).items():
        try:
            results[currency] = fx_sync.fetch_pair(
                db, currency, max(start, earliest), end
            )
        except Exception as e:
            db.rollback()
            errors[currency] = str(e) or type(e).__name__
    return results, errors


def _repair_benchmarks(
    db: Session, start: date, end: date
) -> tuple[dict[str, int], dict[str, str]]:
    """Re-fetch [start, end] of every benchmark with stored bars in that window."""
    results: dict[str, int] = {}
    errors: dict[str, str] = {}
    stored = _stored_since(db, BenchmarkMarketData.benchmark, BenchmarkMarketData.date, start)
    for symbol, earliest in stored.items():
        try:
            results[symbol] = benchmarks.fetch_and_store(
                db, symbol, max(start, earliest), end
            )
        except Exception as e:
            db.rollback()
            errors[symbol] = str(e) or type(e).__name__
    return results, errors


def repair_unfinished_bars(
    db: Session,
    days: int = REPAIR_WINDOW_DAYS,
    chunk_size: int = BULK_HISTORY_CHUNK_SIZE,
    delay_between_chunks: float = BULK_HISTORY_CHUNK_DELAY_SECONDS,
) -> dict:
    """Delete unfinished bars and re-fetch the last `days` days everywhere.

    Returns:
        Dict with 'removed' (unfinished rows deleted), 'results' and 'errors'
        keyed by kind ('tickers', 'fx', 'benchmarks') then by symbol/currency,
        and 'total_rows' (rows re-stored).
    """
    end = finished_bars.last_finished_day()
    start = finished_bars.today() - timedelta(days=days)
    removed = _delete_unfinished(db, end)

    tickers = _repair_tickers(db, start, end, chunk_size, delay_between_chunks)
    fx = _repair_fx(db, start, end)
    benchmarks = _repair_benchmarks(db, start, end)

    results = {"tickers": tickers[0], "fx": fx[0], "benchmarks": benchmarks[0]}
    errors = {"tickers": tickers[1], "fx": fx[1], "benchmarks": benchmarks[1]}
    return {
        "removed": removed,
        "results": results,
        "errors": errors,
        "total_rows": sum(sum(kind.values()) for kind in results.values()),
    }
