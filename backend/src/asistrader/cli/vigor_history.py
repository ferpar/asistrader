"""Keep the Vigor history (ADR 0006): daily snapshots kept as a stored view.

Usage:
    python -m asistrader.cli.vigor_history [run] [--as-of YYYY-MM-DD]
    python -m asistrader.cli.vigor_history rebuild [SERIES ...] [--as-of YYYY-MM-DD] [--since YYYY-MM-DD]

`run` (the default) is what the worker's hourly job does
(`asistrader.tasks.refresh_vigor_history`, ADR 0008), run by hand. It brings
every instrument, Benchmark, Basket and Portfolio up to `--as-of` (default:
yesterday, the last finished session):

  * a new series is backfilled for a year;
  * a series whose inputs changed (a Basket's members, a Portfolio's
    Transactions, a Symbol's history loaded further back) or whose snapshots
    were computed with other bounds is recomputed in full;
  * any other series gains its new days, and its last week is recomputed so
    bars that landed late count.

It is safe to run more than once a day: each series is rewritten, never
duplicated. Series of deleted Baskets, Portfolios and instruments are
dropped.

`rebuild` regenerates every series, or only the given ones
(`instrument:AAPL`, `basket:3`, `portfolio:7`), from the sources, over the
range each already has (or from `--since`). Run it after committing new
`BOUNDS` from `calibrate_vigor` (the hourly run would also notice the new
bounds and recompute) or after repairing bars.

Exits 1 when market data is unavailable. A Portfolio whose Transactions
don't replay is skipped and reported, not a failure.

Uses the configured DATABASE_URL and MARKET_DATA_* adapters.
"""

from __future__ import annotations

import argparse
import logging
import time
from datetime import date

from sqlalchemy.orm import Session

from asistrader.db.database import SessionLocal
from asistrader.market_data.bars import BarsUnavailableError
from asistrader.services.vigor.history import RefreshReport, SeriesRef, refresh

logger = logging.getLogger(__name__)


def _series(text: str) -> SeriesRef:
    try:
        return SeriesRef.parse(text)
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e)) from e


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="asistrader.cli.vigor_history",
        description="Write the daily Vigor history (the hourly run, by hand) or rebuild it from the sources.",
    )
    parser.add_argument("command", nargs="?", choices=["run", "rebuild"], default="run")
    parser.add_argument(
        "series",
        nargs="*",
        type=_series,
        help="rebuild only: the series to rebuild (default: all), as instrument:SYMBOL, basket:ID or portfolio:ID.",
    )
    parser.add_argument(
        "--as-of", type=date.fromisoformat, default=None, help="Last day to write (default: yesterday)."
    )
    parser.add_argument(
        "--since",
        type=date.fromisoformat,
        default=None,
        help="rebuild only: first day (default: each series' first stored day, or a year back).",
    )
    return parser


def _print(report: RefreshReport, seconds: float) -> None:
    print(
        f"Vigor history through {report.end}: {len(report.backfilled)} series computed in full, "
        f"{len(report.extended)} extended, {report.rows} rows written, {report.pruned} pruned "
        f"({seconds:.1f}s)"
    )
    for ref in report.backfilled:
        print(f"  full: {ref}")
    for ref, reason in report.skipped.items():
        print(f"  skipped {ref}: {reason}")
    for ref in report.conflicts:
        print(f"  written meanwhile by another process: {ref}")


def main(argv: list[str] | None = None, session: Session | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "run" and (args.series or args.since):
        _parser().error("SERIES and --since are for rebuild")

    owns_session = session is None
    if session is None:
        session = SessionLocal()
    started = time.monotonic()
    try:
        if args.command == "rebuild":
            report = refresh(
                session, args.as_of, args.series or None, rebuild=True, since=args.since
            )
        else:
            report = refresh(session, args.as_of)
    except BarsUnavailableError as e:
        print(f"Market data unavailable: {e}")
        return 1
    finally:
        if owns_session:
            session.close()
    _print(report, time.monotonic() - started)
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    raise SystemExit(main())
