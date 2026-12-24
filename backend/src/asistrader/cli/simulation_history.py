"""The Simulations' history: backfill bars and FX to 2015, and report the
eligible universe (#149).

Usage:
    python -m asistrader.cli.simulation_history backfill [--since YYYY-MM-DD]
        [--chunk-size N] [--delay SECONDS] [--max-waits N]
    python -m asistrader.cli.simulation_history report [--since YYYY-MM-DD]
        [--today YYYY-MM-DD] [--every-months N] [--min-closes N] [--window-days N]
        [--share S ...]

`backfill` tracks every ticker and Benchmark, then every currency the
universe trades in and every Portfolio's, through Coverage from `--since`
(default 2015-01-01), in Yahoo or service mode alike
(`simulation.backfill`). It is a one-off run by hand, never at startup, and
resumable: what it tracked is recorded, so running it again does only
what's left (what failed, or what Tickbase queued). A throttling source is
waited out with backoff; `--max-waits 0` stops at the first throttle
instead. Exits 0 when nothing is left, 1 when something failed, 2 when a
throttle stopped it.

It refuses to start while the market-data catch-up is owed (running or
waiting out a throttle, in Yahoo mode), so the two never pace against Yahoo
at once: exit 3.

`report` says how far the backfill got, how many tickers are eligible for a
Simulation (at least `--min-closes` closes in the `--window-days` calendar
days ending on the day, its own included) on days from 2016-01-01 to today,
the earliest day on which each `--share` of them is at once, and each
currency's first FX rate since `--since`. Exits 1 when market data is
unavailable.

Uses the configured DATABASE_URL and MARKET_DATA_* adapters.
"""

from __future__ import annotations

import argparse
import logging
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from asistrader import market_data
from asistrader.db.database import SessionLocal
from asistrader.market_data.bars import BarsUnavailableError
from asistrader.market_data.fx.port import MAX_FALLBACK_DAYS, FxUnavailableError
from asistrader.models.db import Ticker
from asistrader.simulation import backfill
from asistrader.simulation.engine.universe import MIN_CLOSES, WINDOW_DAYS, Eligibility

FIRST_SIMULATION_DAY = date(2016, 1, 1)
DEFAULT_SHARES = (0.5, 0.75, 0.9, 1.0)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="asistrader.cli.simulation_history",
        description="Backfill bars and FX for Simulations, or report the eligible universe.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("backfill", help="Track everything through Coverage from --since.")
    run.add_argument("--since", type=date.fromisoformat, default=backfill.SINCE)
    run.add_argument("--chunk-size", type=int, default=backfill.CHUNK_SIZE)
    run.add_argument("--delay", type=float, default=backfill.CHUNK_DELAY_SECONDS, help="Seconds between chunks.")
    run.add_argument(
        "--max-waits", type=int, default=None, help="Throttles to wait out before stopping (default: no limit)."
    )
    report = sub.add_parser("report", help="Eligible instruments across the years, and FX coverage.")
    report.add_argument("--since", type=date.fromisoformat, default=backfill.SINCE)
    report.add_argument("--today", type=date.fromisoformat, default=None)
    report.add_argument("--every-months", type=int, default=3)
    report.add_argument("--min-closes", type=int, default=MIN_CLOSES)
    report.add_argument("--window-days", type=int, default=WINDOW_DAYS)
    report.add_argument("--share", type=float, nargs="+", default=list(DEFAULT_SHARES))
    return parser


def report_days(first: date, today: date, every_months: int) -> list[date]:
    """`first`, then every `every_months` months on the same day of the
    month, then `today`."""
    days: list[date] = []
    months = 0
    while True:
        total = first.month - 1 + months
        day = first.replace(year=first.year + total // 12, month=total % 12 + 1)
        if day > today:
            break
        days.append(day)
        months += every_months
    if not days or days[-1] != today:
        days.append(today)
    return days


def universe_candidates(db: Session) -> list[str]:
    """The instruments a Simulation may choose from: every ticker, sorted.
    Benchmarks that aren't tickers are indexes, for the baselines only."""
    return sorted(db.scalars(select(Ticker.symbol)))


def _backfill(db: Session, args: argparse.Namespace) -> int:
    try:
        result = backfill.run(
            db, since=args.since, chunk_size=args.chunk_size, delay=args.delay, max_waits=args.max_waits
        )
    except backfill.CatchUpOwedError as e:
        print(f"Not started: {e}.")
        return 3
    print(
        f"Backfill: {len(result.tracked)} tracked from {result.since}, "
        f"{result.already_done} already done, {result.left} left"
    )
    for name, reason in result.failed.items():
        print(f"  {name}: {reason}")
    if result.stopped_throttled:
        print("Stopped: the source is rate-limiting; run it again later to resume.")
        return 2
    if result.failed:
        print("Some couldn't be tracked (or are queued on the market-data service): run it again later.")
        return 1
    return 0


def _report(db: Session, args: argparse.Namespace) -> int:
    today = args.today or date.today()
    progress = backfill.progress(db, args.since)
    print(f"Backfill from {progress.since}: {progress.done} of {progress.total} tracked, {progress.left} left")
    for name, reason in progress.failed.items():
        print(f"  {name}: {reason}")

    candidates = universe_candidates(db)
    try:
        eligibility = Eligibility.read(
            market_data.bars(db), candidates, min_closes=args.min_closes, window_days=args.window_days
        )
    except BarsUnavailableError as e:
        print(f"Market data unavailable: {e}")
        return 1
    total = len(eligibility.symbols)
    print(
        f"Eligible (at least {args.min_closes} closes in the {args.window_days} days to the day), "
        f"of {total} tickers:"
    )
    for day in report_days(FIRST_SIMULATION_DAY, today, args.every_months):
        count = eligibility.count_on(day)
        print(f"  {day.isoformat()}  {count:5d}  {(count / total if total else 0):4.0%}")
    if total:
        print("Earliest day with, at once,")
        for share in args.share:
            earliest = eligibility.earliest_with_share(share)
            needed = eligibility.count_for_share(share)
            print(f"  {share:.0%} of them ({needed}): {earliest.isoformat() if earliest else 'not yet'}")

    currencies = backfill.currencies(db)
    if currencies:
        try:
            first = backfill.fx_first_rates(db, currencies, args.since, today)
        except FxUnavailableError as e:
            print(f"FX unavailable: {e}")
            return 1
        print(f"FX from {args.since}:")
        late = args.since + timedelta(days=MAX_FALLBACK_DAYS)
        for currency, day in first.items():
            if day is None:
                print(f"  {currency}  no rate since {args.since}")
            else:
                print(f"  {currency}  first rate {day}{'  (starts late)' if day > late else ''}")
    return 0


def main(argv: list[str] | None = None, session: Session | None = None) -> int:
    args = _parser().parse_args(argv)
    owns_session = session is None
    if session is None:
        session = SessionLocal()
    try:
        return _backfill(session, args) if args.command == "backfill" else _report(session, args)
    finally:
        if owns_session:
            session.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    raise SystemExit(main())
