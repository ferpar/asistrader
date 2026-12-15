"""One-off repair of daily bars stored while their session was still open.

Usage:
    python -m asistrader.cli.repair_unfinished_bars [--days N]

Deletes every stored bar of a ticker, FX pair or benchmark dated today (UTC)
or later, then re-fetches the last N calendar days (default 7, ending
yesterday) of every ticker, FX pair and benchmark with bars in that window and
overwrites them with Yahoo's finished bars. Safe to rerun. Every past
mid-session sync may have left a provisional bar behind, so a larger --days
(e.g. 3650) rewrites the whole stored history; tickers are fetched in chunks.

A Yahoo-mode maintenance operation, run through the Yahoo adapter's sync:
see `asistrader.market_data.yahoo_sync.unfinished_bars`. Uses the configured
DATABASE_URL.
"""

from __future__ import annotations

import argparse
import sys

from sqlalchemy.orm import Session

from asistrader.db.database import SessionLocal
from asistrader.market_data.yahoo_sync.unfinished_bars import (
    REPAIR_WINDOW_DAYS,
    repair_unfinished_bars,
)


def main(argv: list[str] | None = None, session: Session | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="asistrader.cli.repair_unfinished_bars",
        description="Re-fetch recent bars so none stored mid-session survives.",
    )
    parser.add_argument(
        "--days",
        type=int,
        default=REPAIR_WINDOW_DAYS,
        help=f"Calendar days to re-fetch, ending yesterday (default: {REPAIR_WINDOW_DAYS}).",
    )
    args = parser.parse_args(argv)
    if args.days < 1:
        parser.error("--days must be at least 1")

    owns_session = session is None
    if session is None:
        session = SessionLocal()
    try:
        result = repair_unfinished_bars(session, args.days)
    finally:
        if owns_session:
            session.close()

    error_count = 0
    for kind, rows_by_symbol in result["results"].items():
        for symbol, rows in rows_by_symbol.items():
            print(f"{kind} {symbol}: {rows} rows")
    for kind, errors in result["errors"].items():
        for symbol, message in errors.items():
            print(f"{kind} {symbol}: error: {message}", file=sys.stderr)
            error_count += 1
    print(
        f"removed: {result['removed']} unfinished rows, "
        f"total: {result['total_rows']} rows, {error_count} errors"
    )
    return 1 if error_count else 0


if __name__ == "__main__":
    raise SystemExit(main())
