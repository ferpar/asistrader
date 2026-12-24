"""The Simulations' history backfill: bars and FX back to 2015 (#149).

Simulations stand on a past date from 2016 on, and the Radar needs about 400
sessions of bars before it (`simulation.engine.universe`). So every ticker
and Benchmark, then every currency the universe trades in (the tickers' and
Benchmarks' currencies and every Portfolio's own), is tracked once through
Coverage from `SINCE`: `market_data.coverage(db).track(symbols, currencies,
since)`, whatever adapter serves it. In Yahoo mode that fetches the missing
history into AsisTrader's tables; in service mode Tickbase loads it (a
Symbol it queues is retried by the next run).

Run by hand, never at startup: `python -m asistrader.cli.simulation_history
backfill`.

  * **Resumable.** Each instrument and currency tracked is recorded in
    `history_backfill_items` after every chunk, so a run stopped anywhere (a
    crash, Ctrl-C, `max_waits`) resumes with what's left; one that failed is
    tried again by the next run. A run from an earlier day than the one
    recorded tracks it again.
  * **Paced.** Chunks of `CHUNK_SIZE`, `CHUNK_DELAY_SECONDS` apart, like the
    Yahoo catch-up (`market_data.catch_up`).
  * **Throttling is waited out.** A chunk the source throttles
    (`TrackStatus.throttled`: Yahoo's "Too Many Requests", Tickbase's 429)
    is tracked again, the throttled part of it, after the catch-up's backoff
    (5 min doubling to 2 h, by consecutive throttles; a clean chunk resets
    it). `max_waits` stops the run instead once it has waited that often.

Currencies are read after the instruments are tracked: tracking refreshes
their facts, a currency included.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from asistrader import market_data
from asistrader.market_data.catch_up import backoff
from asistrader.market_data.fx import pairs_for
from asistrader.models.db import Benchmark, HistoryBackfillItem, Portfolio, Ticker

logger = logging.getLogger(__name__)

SINCE = date(2015, 1, 1)

CHUNK_SIZE = 5
CHUNK_DELAY_SECONDS = 5.0

SYMBOL = "symbol"
CURRENCY = "currency"

Sleep = Callable[[float], None]


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


# ── What the universe is made of ──


def universe_candidates(db: Session) -> list[str]:
    """The instruments a Simulation may choose from: every ticker, sorted.
    Benchmarks that aren't tickers are indexes, for the baselines only."""
    return sorted(db.scalars(select(Ticker.symbol)))


def instruments(db: Session) -> list[str]:
    """Every ticker and Benchmark, each once, sorted."""
    return sorted({*db.scalars(select(Ticker.symbol)), *db.scalars(select(Benchmark.symbol))})


def currencies(db: Session) -> list[str]:
    """Every currency the universe trades in (its tickers' and Benchmarks')
    and every Portfolio's, canonical (pence are pounds) and without USD, the
    anchor; sorted."""
    held = {
        *db.scalars(select(Ticker.currency)),
        *db.scalars(select(Benchmark.currency)),
        *db.scalars(select(Portfolio.currency)),
    }
    return sorted(pairs_for(c for c in held if c))


# ── The run ──


@dataclass
class BackfillReport:
    """What a run did. Items are named `kind:key` (`symbol:KO`,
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


def _record(db: Session, kind: str, key: str, since: date, error: str | None) -> None:
    row = db.get(HistoryBackfillItem, (kind, key))
    if row is None:
        row = HistoryBackfillItem(kind=kind, key=key, attempts=0)
        db.add(row)
    row.since = since
    row.attempts = (row.attempts or 0) + 1
    row.tracked_at = _now() if error is None else None
    row.last_error = error


class _Pacer:
    """The pause between chunks and the backoff after a throttle, across the
    whole run."""

    def __init__(self, sleep: Sleep, delay: float, max_waits: int | None, report: BackfillReport) -> None:
        self._sleep = sleep
        self._delay = delay
        self._max_waits = max_waits
        self._report = report
        self._started = False
        self._throttles = 0

    def before_chunk(self) -> None:
        if self._started:
            self._sleep(self._delay)
        self._started = True

    def clean(self) -> None:
        self._throttles = 0

    def throttled(self) -> bool:
        """Wait out a throttle; False when `max_waits` says stop instead."""
        if self._max_waits is not None and len(self._report.waits) >= self._max_waits:
            return False
        self._throttles += 1
        wait = backoff(self._throttles).total_seconds()
        self._report.waits.append(wait)
        logger.warning(
            "Simulation history backfill: the source is rate-limiting; waiting %g min (throttle %d in a row)",
            wait / 60,
            self._throttles,
        )
        self._sleep(wait)
        return True


def _track(
    db: Session,
    kind: str,
    keys: Sequence[str],
    since: date,
    chunk_size: int,
    pacer: _Pacer,
    report: BackfillReport,
) -> bool:
    """Track `keys` of one kind in chunks. Returns False when a throttle
    stopped it (`max_waits`)."""
    queue = [list(keys[i : i + chunk_size]) for i in range(0, len(keys), chunk_size)]
    retrying = False
    while queue:
        chunk = queue.pop(0)
        if not retrying:
            pacer.before_chunk()
        coverage = market_data.coverage(db)
        result = coverage.track(chunk, [], since) if kind == SYMBOL else coverage.track([], chunk, since)
        statuses = result.symbols if kind == SYMBOL else result.currencies
        throttled: list[str] = []
        for key in chunk:
            status = statuses[key.upper() if kind == SYMBOL else key]
            name = f"{kind}:{key}"
            if status.throttled:
                throttled.append(key)
                continue
            _record(db, kind, key, since, status.error)
            if status.ok:
                report.tracked.append(name)
                report.stored += status.stored
            else:
                report.failed[name] = status.error or ""
                logger.warning("Simulation history backfill: %s failed: %s", name, status.error)
        db.commit()
        logger.info(
            "Simulation history backfill: %s tracked from %s (%d left in this pass)",
            ", ".join(c for c in chunk if c not in throttled) or "nothing",
            since.isoformat(),
            sum(len(c) for c in queue) + len(throttled),
        )
        if result.throttled:
            if not pacer.throttled():
                report.not_tried += len(throttled) + sum(len(c) for c in queue)
                report.stopped_throttled = True
                return False
            if throttled:
                queue.insert(0, throttled)
            retrying = True
        else:
            pacer.clean()
            retrying = False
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
    skipping what an earlier run did. See the module's docstring."""
    report = BackfillReport(since=since)
    pacer = _Pacer(sleep, delay, max_waits, report)
    for kind, list_keys in ((SYMBOL, instruments), (CURRENCY, currencies)):
        keys = list_keys(db)
        done = _done(db, kind, since)
        todo = [k for k in keys if k not in done]
        report.already_done += len(keys) - len(todo)
        logger.info(
            "Simulation history backfill: %d %s(s) to track from %s, %d already done",
            len(todo),
            kind,
            since.isoformat(),
            len(keys) - len(todo),
        )
        if not _track(db, kind, todo, since, chunk_size, pacer, report):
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
        failed.update({f"{kind}:{k}": errors[k] for k in keys if k not in finished and k in errors})
    return Progress(since=since, total=total, done=done, failed=failed)


def fx_first_rates(
    db: Session, currencies: Sequence[str], since: date, until: date
) -> dict[str, date | None]:
    """Each currency's first stored rate in [since, until], or None when it
    has none. Raises `FxUnavailableError` when the source can't be asked."""
    table = market_data.fx(db).rate_table(list(currencies), since, until)
    first: dict[str, date | None] = {}
    for currency in currencies:
        history = table.history(currency)
        first[currency] = history[0].date if history else None
    return first
