"""An index Instrument's (a benchmark's) bars in Yahoo mode: the gap sync into
`benchmark_market_data`. Mirrors `tickers`, without adjusted closes or Splits
(an index has neither)."""

from datetime import date

import pandas as pd
from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from asistrader.market_data.yahoo_sync import finished_bars
from asistrader.market_data.yahoo_sync.history import (
    fetch_from_yfinance,
    get_last_trading_day,
    get_next_trading_day,
)
from asistrader.models.db import BenchmarkMarketData
from asistrader.services.benchmark_service import ensure_benchmark_exists


def store_benchmark_market_data(db: Session, symbol: str, df: pd.DataFrame) -> int:
    """Upsert benchmark OHLCV rows. Mirrors tickers.store_market_data."""
    if df.empty:
        return 0

    rows = []
    for idx, row in df.iterrows():
        data_date = idx.date() if hasattr(idx, "date") else idx
        rows.append(
            {
                "benchmark": symbol,
                "date": data_date,
                "open": float(row["Open"]) if pd.notna(row["Open"]) else None,
                "high": float(row["High"]) if pd.notna(row["High"]) else None,
                "low": float(row["Low"]) if pd.notna(row["Low"]) else None,
                "close": float(row["Close"]) if pd.notna(row["Close"]) else None,
                "volume": float(row["Volume"]) if pd.notna(row["Volume"]) else None,
            }
        )

    if not rows:
        return 0

    stmt = pg_insert(BenchmarkMarketData).values(rows)
    stmt = stmt.on_conflict_do_update(
        constraint="uq_benchmark_market_data_benchmark_date",
        set_={
            "open": stmt.excluded.open,
            "high": stmt.excluded.high,
            "low": stmt.excluded.low,
            "close": stmt.excluded.close,
            "volume": stmt.excluded.volume,
        },
    )
    db.execute(stmt)
    db.commit()
    return len(rows)


def get_data_bounds(db: Session, symbol: str) -> tuple[date | None, date | None]:
    """Earliest and latest stored dates for a benchmark."""
    result = (
        db.query(func.min(BenchmarkMarketData.date), func.max(BenchmarkMarketData.date))
        .filter(BenchmarkMarketData.benchmark == symbol)
        .first()
    )
    if result:
        return result[0], result[1]
    return None, None


def fetch_and_store(db: Session, symbol: str, start_date: date, end_date: date) -> int:
    """Fetch from yfinance and upsert into benchmark_market_data."""
    ensure_benchmark_exists(db, symbol)
    df = fetch_from_yfinance(symbol, start_date, end_date)
    return store_benchmark_market_data(db, symbol, df)


def sync_benchmark(db: Session, symbol: str, start_date: date) -> dict:
    """Sync a single benchmark from start_date, only fetching gaps.

    Only finished daily bars are stored (`finished_bars`): fetches end
    yesterday in UTC, never today.
    """
    today = finished_bars.today()
    end = finished_bars.last_finished_day()
    last_trading_day = get_last_trading_day(today)
    earliest, latest = get_data_bounds(db, symbol)
    fetched = 0

    if earliest is None or latest is None:
        fetched = fetch_and_store(db, symbol, start_date, end)
    else:
        first_expected_trading_day = get_next_trading_day(start_date)
        if earliest > first_expected_trading_day:
            backward_end = earliest - pd.Timedelta(days=1)
            backward_end_date = (
                backward_end.date() if hasattr(backward_end, "date") else backward_end
            )
            fetched += fetch_and_store(db, symbol, start_date, backward_end_date)

        if latest < last_trading_day:
            forward_start = latest + pd.Timedelta(days=1)
            forward_start_date = (
                forward_start.date() if hasattr(forward_start, "date") else forward_start
            )
            fetched += fetch_and_store(db, symbol, forward_start_date, end)

    return {"fetched": fetched, "skipped": fetched == 0}
