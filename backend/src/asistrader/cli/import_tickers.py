"""Import a list of instruments as tickers (#131).

Usage:
    python -m asistrader.cli.import_tickers [FILE]

FILE is a JSON list like `db/large_caps.json` (the default): every stock worth
at least 50 billion USD, one primary listing per company, generated and
reviewed with `scripts/screen_large_caps.py`. Each Symbol AsisTrader doesn't
have yet is created from its Instrument facts, like a ticker a user adds, and
the new ones are tracked in one Coverage call over the Radar window
(`MEMBER_HISTORY_DAYS`); the market data deepens their history afterwards.
Tickers show on the Radar as soon as they exist.

Symbols AsisTrader already has are skipped, so it's safe to rerun: after
regenerating the list, or after a run the market-data outage stopped. A
Symbol the market doesn't know is reported without stopping the others.

Uses the configured DATABASE_URL and market-data adapters.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, timedelta
from pathlib import Path

from sqlalchemy.orm import Session

from asistrader.db.database import SessionLocal
from asistrader.services.basket_service import MEMBER_HISTORY_DAYS
from asistrader.services.ticker_service import import_tickers

LARGE_CAPS = Path(__file__).resolve().parent.parent / "db" / "large_caps.json"


def read_symbols(path: Path) -> list[str]:
    """The Symbols of a list file: `{"tickers": [{"symbol": ...}, ...]}`."""
    return [entry["symbol"] for entry in json.loads(path.read_text())["tickers"]]


def main(argv: list[str] | None = None, session: Session | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="asistrader.cli.import_tickers",
        description="Create the listed instruments as tickers and track them.",
    )
    parser.add_argument("file", nargs="?", type=Path, default=LARGE_CAPS, help=f"List to import (default: {LARGE_CAPS.name}).")
    args = parser.parse_args(argv)
    symbols = read_symbols(args.file)
    since = date.today() - timedelta(days=MEMBER_HISTORY_DAYS)

    owns_session = session is None
    if session is None:
        session = SessionLocal()
    try:
        result = import_tickers(session, symbols, since)
    finally:
        if owns_session:
            session.close()

    for symbol in result.created:
        print(f"{symbol}: created")
    for symbol in result.unknown:
        print(f"{symbol}: unknown to the market", file=sys.stderr)
    if result.not_attempted:
        print(
            f"market data unavailable ({result.unavailable}): {len(result.not_attempted)} "
            "symbols not imported; rerun to import the rest",
            file=sys.stderr,
        )
    print(
        f"created: {len(result.created)}, already known: {len(result.known)}, "
        f"unknown: {len(result.unknown)}"
    )
    return 1 if result.unknown or result.not_attempted else 0


if __name__ == "__main__":
    raise SystemExit(main())
