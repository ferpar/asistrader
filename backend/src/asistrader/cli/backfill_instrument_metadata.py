"""Manual backfill of instrument metadata for existing tickers.

Usage:
    python -m asistrader.cli.backfill_instrument_metadata [SYMBOL ...]

For every ticker (or only the given symbols) missing its instrument type or
listing country, reads its Instrument facts through the market-data port and
fills what is missing; those two fields decide a Holding's Asset Class.
Complete tickers are skipped. Likewise fills the Market (listing country) of
Benchmarks that don't have it yet (a Benchmark the market can't place is
reported but doesn't fail the run). Then stores every ticker's (or the given
symbols') split events from Yahoo, which Portfolios apply automatically; sync
only records the splits in the bars it fetches, so history loaded before
splits were recorded needs this pass. Events are upserted, so it is safe to
rerun. The Split step is a Yahoo-mode maintenance operation: it runs the
Yahoo adapter's sync (`market_data.yahoo_sync.tickers`) directly.

Tracking (Yahoo Coverage) does the same once per ticker it tracks
(`market_data.yahoo_sync.tickers.repair_ticker_history`); this covers every
ticker at once, e.g. ones no user syncs.

Uses the configured DATABASE_URL.
"""

from __future__ import annotations

import argparse
import sys

from sqlalchemy.orm import Session

from asistrader.db.database import SessionLocal
from asistrader.market_data.yahoo_sync.tickers import backfill_splits
from asistrader.services import benchmark_service
from asistrader.services.ticker_service import backfill_instrument_metadata


def main(argv: list[str] | None = None, session: Session | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="asistrader.cli.backfill_instrument_metadata",
        description="Fill instrument type, listing country and split events on existing tickers.",
    )
    parser.add_argument("symbols", nargs="*", help="Limit to these symbols (default: all).")
    args = parser.parse_args(argv)

    owns_session = session is None
    if session is None:
        session = SessionLocal()
    try:
        result = backfill_instrument_metadata(session, args.symbols or None)
        markets = benchmark_service.backfill_markets(session, args.symbols or None)
        splits = backfill_splits(session, args.symbols or None)
    finally:
        if owns_session:
            session.close()

    for symbol, meta in result["results"].items():
        print(f"{symbol}: {meta['instrument_type'] or '?'} {meta['listing_country'] or '?'}")
    for symbol, message in result["errors"].items():
        print(f"{symbol}: error: {message}", file=sys.stderr)
    print(f"total: {len(result['results'])} tickers, {len(result['errors'])} errors")
    for symbol, market in markets["results"].items():
        print(f"{symbol}: market {market}")
    for symbol, message in markets["errors"].items():
        print(f"{symbol}: market error: {message}", file=sys.stderr)
    print(f"benchmarks: {len(markets['results'])} markets, {len(markets['errors'])} errors")
    for symbol, count in splits["results"].items():
        if count:
            print(f"{symbol}: {count} split{'s' if count != 1 else ''}")
    for symbol, message in splits["errors"].items():
        print(f"{symbol}: splits error: {message}", file=sys.stderr)
    print(f"splits: {sum(splits['results'].values())} events, {len(splits['errors'])} errors")
    return 1 if result["errors"] or splits["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
