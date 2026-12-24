"""The Simulations' history backfill: bars and FX back to 2015 (#149).

Simulations stand on a past date from 2016 on, and the Radar draws a card
from the closes of the 400 calendar days ending on it
(`simulation.engine.universe`). So every ticker and Benchmark, then every
currency the universe trades in (the tickers' and Benchmarks' currencies,
every Portfolio's own and EUR, the default Simulation currency), is tracked
once through Coverage from `SINCE`: `market_data.coverage(db).track(symbols,
currencies, since)`, whatever adapter serves it. In Yahoo mode that fetches
the missing history into AsisTrader's tables; in service mode Tickbase loads
it (a Symbol it queues is retried by the next run).

Run by hand, never at startup: `python -m asistrader.cli.simulation_history
backfill`.

  * **Resumable.** Each instrument and currency tracked is recorded in
    `history_backfill_items` after every chunk, so a run stopped anywhere (a
    crash, Ctrl-C, `max_waits`) resumes with what's left; one that failed is
    tried again by the next run. A run from an earlier day than the one
    recorded tracks it again.
  * **Paced like the Yahoo catch-up** (`market_data.catch_up`), with its
    chunks (`CHUNK_SIZE`, `CHUNK_DELAY_SECONDS` apart) and its
    `track_chunk`. It refuses to start while the catch-up is owed (running,
    waiting out a throttle or not started yet), so the two never pace
    against Yahoo at once.
  * **Throttling is waited out.** A chunk the source throttles
    (`TrackStatus.throttled`: Yahoo's "Too Many Requests", Tickbase's 429)
    is tracked again after the catch-up's backoff (5 min doubling to 2 h, by
    consecutive throttles; a clean chunk resets it). Tracking is idempotent,
    so redoing what the chunk did before the throttle is harmless.
    `max_waits` stops the run instead once it has waited that often.

Currencies are read after the instruments are tracked: tracking refreshes
their facts, a currency included.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from asistrader import market_data
from asistrader.market_data import catch_up
from asistrader.market_data.catch_up import (
    CHUNK_DELAY_SECONDS,
    CHUNK_SIZE,
    CURRENCY,
    SYMBOL,
    Item,
    backoff,
    track_chunk,
    utc_now,
)
from asistrader.market_data.fx import pairs_for
from asistrader.models.db import Benchmark, HistoryBackfillItem, Portfolio, Ticker

logger = logging.getLogger(__name__)

SINCE = date(2015, 1, 1)

# Simulations default to EUR, so its rates are backfilled whoever holds it.
SIMULATION_CURRENCY = "EUR"

__all__ = [
    "CHUNK_DELAY_SECONDS",
    "CHUNK_SIZE",
    "SINCE",
    "BackfillReport",
    "CatchUpOwedError",
    "Progress",
    "currencies",
    "fx_first_rates",
    "instruments",
    "progress",
    "run",
]

Sleep = Callable[[float], None]


class CatchUpOwedError(Exception):
    """The market-data catch-up is owed (running, waiting or about to start):
    the backfill would pace against Yahoo alongside it."""


# ── What gets tracked ──


def instruments(db: Session) -> list[str]:
    """Every ticker and Benchmark, each once, sorted."""
    return sorted({*db.scalars(select(Ticker.symbol)), *db.scalars(select(Benchmark.symbol))})


def currencies(db: Session) -> list[str]:
    """Every currency the universe trades in (its tickers' and Benchmarks'),
    every Portfolio's (not a Simulated Portfolio's) and EUR, canonical
    (pence are pounds) and without USD, the anchor; sorted."""
    held = {
        SIMULATION_CURRENCY,
        *db.scalars(select(Ticker.currency)),
        *db.scalars(select(Benchmark.currency)),
        *db.scalars(select(Portfolio.currency).where(Portfolio.simulated.is_(False))),
    }
    return sorted(pairs_for(c for c in held if c))


# ── The run ──


@dataclass
class BackfillReport:
    """What a run did. Items are named by their cursor (`symbol:KO`,
    `currency:EUR`).

    `left` is what's still to do after it: what failed, and what a throttle
    stopped it before (`stopped_throttled`, with `max_waits`)."""

    since: date
    tracked: list[str] = field(default_factory=list)
    failed: dict[str, str] = field(default_factory=dict)
    already_done: int = 0
    stored: int = 0
    waits: list[float] = field(default_factory=list)
    stopped_throttled: bool = False
    not_tried: int = 0

    @property
    def left(self) -> int:
        return len(self.failed) + self.not_tried


def _done(db: Session, kind: str, since: date) -> set[str]:
    return set(
        db.scalars(
            select(HistoryBackfillItem.key).where(
                HistoryBackfillItem.kind == kind,
                HistoryBackfillItem.tracked_at.isnot(None),
                HistoryBackfillItem.since <= since,
            )
        )
    )


def _record(db: Session, item: Item, error: str | None) -> None:
    row = db.get(HistoryBackfillItem, (item.kind, item.key))
    if row is None:
        row = HistoryBackfillItem(kind=item.kind, key=item.key, attempts=0)
        db.add(row)
    row.since = item.since
    row.attempts = (row.attempts or 0) + 1
    row.tracked_at = utc_now() if error is None else None
    row.last_error = error


class _Pacer:
    """The pause between chunks and the backoff after a throttle, across the
    whole run."""

    def __init__(self, sleep: Sleep, delay: float, max_waits: int | None) -> None:
        self._sleep = sleep
        self._delay = delay
        self._max_waits = max_waits
        self._started = False
        self._throttles = 0
        self.waits: list[float] = []

    def before_chunk(self) -> None:
        if self._started:
            self._sleep(self._delay)
        self._started = True

    def clean(self) -> None:
        self._throttles = 0

    def throttled(self, reason: str) -> bool:
        """Wait out a throttle; False when `max_waits` says stop instead."""
        if self._max_waits is not None and len(self.waits) >= self._max_waits:
            return False
        self._throttles += 1
        wait = backoff(self._throttles).total_seconds()
        self.waits.append(wait)
        logger.warning(
            "Simulation history backfill: the source is rate-limiting (%s); waiting %g min (throttle %d in a row)",
            reason,
            wait / 60,
            self._throttles,
        )
        self._sleep(wait)
        return True


def _track(
    db: Session, items: Sequence[Item], chunk_size: int, pacer: _Pacer, report: BackfillReport
) -> bool:
    """Track `items` in chunks, recording each chunk's outcome. Returns
    False when a throttle stopped it (`max_waits`)."""
    queue = [list(items[i : i + chunk_size]) for i in range(0, len(items), chunk_size)]
    retrying = False
    while queue:
        chunk = queue[0]
        if not retrying:
            pacer.before_chunk()
        result = track_chunk(db, chunk)
        if result.throttle is not None:
            if not pacer.throttled(result.throttle):
                report.not_tried += sum(len(c) for c in queue)
                report.stopped_throttled = True
                return False
            retrying = True
            continue
        queue.pop(0)
        pacer.clean()
        retrying = False
        for item in chunk:
            error = result.errors.get(item.key.upper() if item.kind == SYMBOL else item.key)
            _record(db, item, error)
            if error is None:
                report.tracked.append(item.cursor)
            else:
                report.failed[item.cursor] = error
                logger.warning("Simulation history backfill: %s failed: %s", item.cursor, error)
        report.stored += result.stored
        db.commit()
        logger.info(
            "Simulation history backfill: %s tracked from %s (%d left in this pass)",
            ", ".join(item.key for item in chunk),
            chunk[0].since.isoformat(),
            sum(len(c) for c in queue),
        )
    return True


def run(
    db: Session,
    since: date = SINCE,
    sleep: Sleep = time.sleep,
    chunk_size: int = CHUNK_SIZE,
    delay: float = CHUNK_DELAY_SECONDS,
    max_waits: int | None = None,
) -> BackfillReport:
    """Track every ticker and Benchmark, then every currency, from `since`,
    skipping what an earlier run did. See the module's docstring.

    Raises `CatchUpOwedError`, tracking nothing, while the market-data
    catch-up is owed."""
    if catch_up.status(db).owed:
        raise CatchUpOwedError(
            "the market-data catch-up is running or waiting (GET /api/market-data/catch-up); "
            "run the backfill once it has finished"
        )
    pacer = _Pacer(sleep, delay, max_waits)
    report = BackfillReport(since=since, waits=pacer.waits)
    for kind, list_keys in ((SYMBOL, instruments), (CURRENCY, currencies)):
        keys = list_keys(db)
        done = _done(db, kind, since)
        todo = [Item(kind, k, since) for k in keys if k not in done]
        report.already_done += len(keys) - len(todo)
        logger.info(
            "Simulation history backfill: %d %s(s) to track from %s, %d already done",
            len(todo),
            kind,
            since.isoformat(),
            len(keys) - len(todo),
        )
        if not _track(db, todo, chunk_size, pacer, report):
            if kind == SYMBOL:
                report.not_tried += len([c for c in currencies(db) if c not in _done(db, CURRENCY, since)])
            return report
    return report


# ── What it left ──


@dataclass(frozen=True)
class Progress:
    """How far the backfill from `since` has got over today's instruments
    and currencies: how many there are, which are done, and the last error
    of those that failed."""

    since: date
    total: int
    done: int
    failed: dict[str, str]

    @property
    def left(self) -> int:
        return self.total - self.done


def progress(db: Session, since: date = SINCE) -> Progress:
    total = done = 0
    failed: dict[str, str] = {}
    for kind, list_keys in ((SYMBOL, instruments), (CURRENCY, currencies)):
        keys = list_keys(db)
        finished = _done(db, kind, since)
        errors = {
            row.key: row.last_error or ""
            for row in db.scalars(
                select(HistoryBackfillItem).where(
                    HistoryBackfillItem.kind == kind, HistoryBackfillItem.tracked_at.is_(None)
                )
            )
        }
        total += len(keys)
        done += sum(1 for k in keys if k in finished)
        failed.update({Item(kind, k, since).cursor: errors[k] for k in keys if k not in finished and k in errors})
    return Progress(since=since, total=total, done=done, failed=failed)


def fx_first_rates(
    db: Session, codes: Sequence[str], since: date, until: date
) -> dict[str, date | None]:
    """Each currency of `codes`' first stored rate in [since, until], or None
    when it has none. Raises `FxUnavailableError` when the source can't be
    asked."""
    table = market_data.fx(db).rate_table(list(codes), since, until)
    first: dict[str, date | None] = {}
    for code in codes:
        history = table.history(code)
        first[code] = history[0].date if history else None
    return first
