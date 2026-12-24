"""The one-off catch-up sync owed when Coverage switches back to Yahoo mode.

AsisTrader's market-data tables are never dropped, and nothing writes to them
while another adapter serves Coverage (ADR 0005). So when Coverage is served
by the Yahoo adapter again, the tables are behind by however long that lasted,
and a Split or dividend may have happened meanwhile. The catch-up tracks
every known ticker, benchmark and FX currency once through
`market_data.coverage(db).track`, whose Yahoo gap sync fills the gap and
restates an instrument's stored history on a new Split or dividend
(ADR 0002).

How it's driven:

  * Every startup records the Coverage adapter in `market_data_state`
    (`record_coverage_adapter`). A startup in Yahoo mode after another mode
    (`service`, `fake`) owes one catch-up; the first startup ever (no record)
    and a Yahoo→Yahoo restart owe none. Logins never start one.
  * The owed catch-up runs in a background thread (`on_startup`'s runner),
    so startup and user requests never wait for it. It works through the
    instruments, then the currencies, in chunks of `CHUNK_SIZE`, pausing
    `CHUNK_DELAY_SECONDS` between chunks to stay under Yahoo's rate limit,
    each chunk in its own DB session.
  * After every chunk it stores how far it got (a cursor) and stamps its
    lease. A restart mid-way resumes after the cursor once the lease is
    stale; tracking is idempotent, so redoing a chunk is harmless. A second
    worker finds the lease held and waits instead of running it again.

When things go wrong:

  * The source rate-limits (a chunk comes back `throttled`): the catch-up
    stops at once, keeps its cursor before that chunk, releases its lease
    and waits (`rate_limited_until`) with exponential backoff (`backoff`:
    5 min doubling to a 2 h cap, by consecutive throttles), then resumes in
    the same thread. A startup during the wait waits too. A chunk tracked
    without a throttle resets the backoff.
  * A Symbol or currency the source couldn't bring up to date (e.g.
    delisted) doesn't stop it. A pass that ends with more than
    `too_many_failures` allows starts over from the beginning after a
    backoff (`retry_at`, by passes made); after `MAX_ATTEMPTS` passes it
    finishes anyway. Either way the failures and the last error are kept.

When it finishes, nothing is owed until the next switch. `status` reports
all of this (`GET /api/market-data/catch-up`), and progress is logged at
INFO by this module's logger ("Market-data catch-up: ..."), made visible
under uvicorn by `on_app_startup`.
"""

import logging
import sys
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from asistrader import market_data
from asistrader.db.database import SessionLocal
from asistrader.market_data.config import MarketDataConfig
from asistrader.market_data.fx import yahoo as yahoo_fx
from asistrader.market_data.yahoo_sync import finished_bars
from asistrader.models.db import Benchmark, MarketDataState, Ticker

logger = logging.getLogger(__name__)

YAHOO = "yahoo"
STATE_ID = 1

# Instruments and currencies tracked per chunk, and the pause between chunks:
# well under the pace that gets Yahoo to throttle (around ~50 calls in quick
# succession; tracking an instrument is one call for its gap, plus one more
# when it restates, plus its currency's).
CHUNK_SIZE = 5
CHUNK_DELAY_SECONDS = 5.0

# Exponential backoff, after a throttle and after a pass with too many
# failures: 5, 10, 20, 40, 80, 120, 120... minutes.
BACKOFF_BASE_SECONDS = 5 * 60
BACKOFF_CAP_SECONDS = 2 * 60 * 60

# A pass may leave this many Symbols and currencies behind (the larger of
# the two) and still finish; with more it's retried, up to MAX_ATTEMPTS
# passes in all (genuinely dead Symbols must not keep it going forever).
FAILURE_THRESHOLD = 5
FAILURE_THRESHOLD_RATIO = 0.1
MAX_ATTEMPTS = 3

# The last error is kept this long at most.
LAST_ERROR_MAX_LENGTH = 500

# A running catch-up stamps its lease after every chunk; a lease this old
# belongs to a process that died (a restart mid-way), and is taken over.
LEASE_SECONDS = 5 * 60
# How often a process that found the lease held checks it again.
LEASE_RETRY_SECONDS = 60.0

# An instrument without stored bars (e.g. added while another adapter served
# Coverage) is tracked this far back, like a user without trades on login.
DEFAULT_LOOKBACK_DAYS = 365

Sleep = Callable[[float], None]
# The current time, naive UTC (as `market_data_state` stores its timestamps).
Clock = Callable[[], datetime]
SessionFactory = Callable[[], Session]
Runner = Callable[[Callable[[], None]], None]


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _aware(moment: datetime | None) -> datetime | None:
    """A naive-UTC or aware time as aware UTC (for the timestamptz columns,
    which SQLite hands back naive)."""
    if moment is None:
        return None
    if moment.tzinfo is None:
        return moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def backoff(n: int) -> timedelta:
    """The wait after the `n`th consecutive throttle, or the `n`th pass with
    too many failures: 5 minutes, doubling, capped at 2 hours."""
    seconds = BACKOFF_BASE_SECONDS * 2 ** max(n - 1, 0)
    return timedelta(seconds=min(seconds, BACKOFF_CAP_SECONDS))


def too_many_failures(failures: int, items: int) -> bool:
    """Whether a pass over `items` Symbols and currencies left too many
    behind to finish: more than 5, or 10% of them if that's more."""
    return failures > max(FAILURE_THRESHOLD, FAILURE_THRESHOLD_RATIO * items)


def _minutes(wait: timedelta) -> str:
    return f"{wait.total_seconds() / 60:g} min"


def _truncate(error: str) -> str:
    if len(error) <= LAST_ERROR_MAX_LENGTH:
        return error
    return error[: LAST_ERROR_MAX_LENGTH - 1] + "…"


# ── Recording the adapter (every startup) ──


_FRESH_CATCH_UP = dict(
    catch_up_cursor=None,
    catch_up_heartbeat_at=None,
    catch_up_failures=0,
    catch_up_last_error=None,
    catch_up_rate_limited_until=None,
    catch_up_throttle_count=0,
    catch_up_retry_at=None,
    catch_up_attempts=0,
)


def record_coverage_adapter(db: Session, adapter: str) -> bool:
    """Record that `adapter` serves Coverage from now on, and say whether a
    catch-up is owed (only ever in Yahoo mode).

    A switch to Yahoo from any other adapter owes one; it's detected by a
    conditional update, so of several workers starting at once only one
    sees the switch. Switching away from Yahoo drops an unfinished catch-up
    (keeping its last outcome): the next switch back owes a fresh one.
    """
    now = utc_now()
    state = MarketDataState.__table__
    if adapter == YAHOO:
        switched = db.execute(
            update(state)
            .where(state.c.id == STATE_ID, state.c.coverage_adapter != YAHOO)
            .values(
                coverage_adapter=YAHOO,
                recorded_at=now,
                catch_up_requested_at=now,
                **_FRESH_CATCH_UP,
            )
        ).rowcount
        if switched:
            logger.info("Market-data catch-up: Coverage switched back to Yahoo; one catch-up is owed")
    else:
        db.execute(
            update(state)
            .where(state.c.id == STATE_ID)
            .values(
                coverage_adapter=adapter,
                catch_up_requested_at=None,
                catch_up_cursor=None,
                catch_up_heartbeat_at=None,
                catch_up_rate_limited_until=None,
                catch_up_throttle_count=0,
                catch_up_retry_at=None,
            )
        )
    found = db.execute(
        update(state).where(state.c.id == STATE_ID).values(recorded_at=now)
    ).rowcount
    if not found:
        # The first startup: nothing to catch up on.
        db.add(MarketDataState(id=STATE_ID, coverage_adapter=adapter, recorded_at=now))
        try:
            db.commit()
        except IntegrityError:
            # Another worker recorded it first.
            db.rollback()
            return record_coverage_adapter(db, adapter)
        return False
    db.commit()
    return adapter == YAHOO and _owed(db)


def _owed(db: Session) -> bool:
    return (
        db.scalar(
            select(MarketDataState.catch_up_requested_at).where(MarketDataState.id == STATE_ID)
        )
        is not None
    )


# ── What it's doing (the status endpoint) ──


@dataclass(frozen=True)
class CatchUpStatus:
    """The recorded Coverage adapter and the catch-up's state; timestamps in
    aware UTC. Before the first startup records anything, nothing is owed
    and the adapter is None."""

    coverage_adapter: str | None = None
    recorded_at: datetime | None = None
    owed: bool = False
    requested_at: datetime | None = None
    cursor: str | None = None
    heartbeat_at: datetime | None = None
    finished_at: datetime | None = None
    failures: int = 0
    last_error: str | None = None
    rate_limited_until: datetime | None = None
    throttle_count: int = 0
    retry_at: datetime | None = None
    attempts: int = 0


def status(db: Session) -> CatchUpStatus:
    row = db.get(MarketDataState, STATE_ID)
    if row is None:
        return CatchUpStatus()
    return CatchUpStatus(
        coverage_adapter=row.coverage_adapter,
        recorded_at=_aware(row.recorded_at),
        owed=row.catch_up_requested_at is not None,
        requested_at=_aware(row.catch_up_requested_at),
        cursor=row.catch_up_cursor,
        heartbeat_at=_aware(row.catch_up_heartbeat_at),
        finished_at=_aware(row.catch_up_finished_at),
        failures=row.catch_up_failures or 0,
        last_error=row.catch_up_last_error,
        rate_limited_until=_aware(row.catch_up_rate_limited_until),
        throttle_count=row.catch_up_throttle_count or 0,
        retry_at=_aware(row.catch_up_retry_at),
        attempts=row.catch_up_attempts or 0,
    )


# ── Scheduling (the app's startup) ──


def start_in_background(job: Callable[[], None]) -> None:
    """Run `job` in a daemon thread: shutting down doesn't wait for it, and a
    catch-up cut short resumes at the next startup."""
    threading.Thread(target=job, name="market-data-catch-up", daemon=True).start()


def on_startup(
    session_factory: SessionFactory,
    adapter: str,
    runner: Runner = start_in_background,
    sleep: Sleep = time.sleep,
    clock: Clock = utc_now,
) -> bool:
    """Record the Coverage adapter and, if a catch-up is owed, hand it to
    `runner`, returning straight away. Returns whether one was handed over."""
    with session_factory() as db:
        owed = record_coverage_adapter(db, adapter)
    if owed:
        runner(lambda: run_catch_up(session_factory, sleep=sleep, clock=clock))
    return owed


def on_app_startup() -> None:
    """The app's lifespan hook: `on_startup` against the app's database and
    the configured Coverage adapter. Never fails the app's start."""
    _show_progress_logs()
    try:
        on_startup(SessionLocal, MarketDataConfig.from_env().coverage)
    except Exception:
        logger.exception("Market-data catch-up: couldn't record the Coverage adapter at startup")


def _show_progress_logs() -> None:
    """uvicorn configures only its own loggers, so the app's INFO logs go
    nowhere; give this one a handler of its own when nothing else would show
    it."""
    if logger.handlers or logging.getLogger().handlers:
        return
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("%(levelname)s:     %(name)s: %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)


# ── The catch-up ──


# An `Item`'s kinds.
SYMBOL = "symbol"
CURRENCY = "currency"


@dataclass(frozen=True)
class Item:
    """One instrument (`kind` SYMBOL) or currency (CURRENCY) to track, from
    `since`."""

    kind: str
    key: str
    since: date

    @property
    def cursor(self) -> str:
        return f"{self.kind}:{self.key}"

    @property
    def order(self) -> tuple[int, str]:
        return _order(self.kind, self.key)


def _order(kind: str, key: str) -> tuple[int, str]:
    return (0 if kind == SYMBOL else 1, key)


def catch_up_items(db: Session) -> list[Item]:
    """Every known ticker and benchmark, then every currency with stored
    rates, in a fixed order, each tracked from its first stored day.

    Tracking from the first stored day fills everything after it without
    extending the history backwards. An instrument with nothing stored is
    tracked from `DEFAULT_LOOKBACK_DAYS` ago.
    """
    symbols = sorted(
        {*db.scalars(select(Ticker.symbol)), *db.scalars(select(Benchmark.symbol))}
    )
    bounds = market_data.bars(db).get_bounds(symbols) if symbols else {}
    fallback = finished_bars.today() - timedelta(days=DEFAULT_LOOKBACK_DAYS)
    items = [Item(SYMBOL, s, bounds[s.upper()].earliest or fallback) for s in symbols]
    first_rates = yahoo_fx.first_dates(db)
    items += [Item(CURRENCY, c, since) for c, since in sorted(first_rates.items())]
    return items


@dataclass(frozen=True)
class ChunkResult:
    """What tracking a chunk did: rows stored, failures, and the first
    throttle (if the source throttled, the chunk didn't complete)."""

    stored: int
    errors: dict[str, str]
    throttle: str | None


def track_chunk(db: Session, chunk: Sequence[Item]) -> ChunkResult:
    """Track a chunk, one `track` call per (kind, since), stopping at the
    first call the source throttles."""
    groups: dict[tuple[str, date], list[str]] = {}
    for item in chunk:
        groups.setdefault((item.kind, item.since), []).append(item.key)
    coverage = market_data.coverage(db)
    stored = 0
    errors: dict[str, str] = {}
    for (kind, since), keys in groups.items():
        if kind == SYMBOL:
            report = coverage.track(keys, [], since)
        else:
            report = coverage.track([], keys, since)
        statuses = {**report.symbols, **report.currencies}
        throttled = [f"{key}: {s.error}" for key, s in statuses.items() if s.throttled]
        if throttled:
            return ChunkResult(stored, errors, throttled[0])
        stored += sum(s.stored for s in statuses.values())
        errors.update(report.errors)
    return ChunkResult(stored, errors, None)


@dataclass(frozen=True)
class _Owed:
    """The owed catch-up's state, read before claiming it."""

    resume_at: datetime | None  # naive UTC: the later of the two waits


def _read_owed(db: Session) -> _Owed | None:
    row = db.get(MarketDataState, STATE_ID)
    if row is None or row.catch_up_requested_at is None:
        return None
    waits = [
        _aware(w).replace(tzinfo=None)
        for w in (row.catch_up_rate_limited_until, row.catch_up_retry_at)
        if w is not None
    ]
    return _Owed(resume_at=max(waits) if waits else None)


def _claim(db: Session, now: datetime) -> str | None:
    """Take the catch-up's lease. Returns "claimed", "held" (another process
    is running it) or None (nothing is owed)."""
    state = MarketDataState.__table__
    claimed = db.execute(
        update(state)
        .where(
            state.c.id == STATE_ID,
            state.c.catch_up_requested_at.isnot(None),
            (state.c.catch_up_heartbeat_at.is_(None))
            | (state.c.catch_up_heartbeat_at < now - timedelta(seconds=LEASE_SECONDS)),
        )
        .values(catch_up_heartbeat_at=now)
    ).rowcount
    db.commit()
    if claimed:
        return "claimed"
    return "held" if _owed(db) else None


def _set(db: Session, **values: object) -> None:
    db.execute(
        update(MarketDataState.__table__).where(MarketDataState.id == STATE_ID).values(**values)
    )
    db.commit()


def _release(db: Session) -> None:
    """Give up the lease, keeping the progress, so the next startup resumes
    straight away."""
    _set(db, catch_up_heartbeat_at=None)


FINISHED = "finished"
WAITING = "waiting"  # throttled, or retrying a pass: resume after the wait
STOPPED = "stopped"


def run_catch_up(
    session_factory: SessionFactory,
    sleep: Sleep = time.sleep,
    chunk_size: int = CHUNK_SIZE,
    delay: float = CHUNK_DELAY_SECONDS,
    clock: Clock = utc_now,
) -> bool:
    """Run the owed catch-up to the end, resuming after its cursor. Returns
    whether this call finished it (False when nothing was owed, or it
    stopped).

    Waits out a rate limit or a pass's retry backoff (`rate_limited_until`,
    `retry_at`) before resuming, including one recorded before this
    process started. Waits while another process holds a fresh lease, and
    returns once that process has finished it. A failure that stops the
    catch-up (not a Symbol or currency the source couldn't bring up to
    date, nor a throttle) releases the lease and leaves it owed, to resume
    at the next startup.
    """
    while True:
        with session_factory() as db:
            owed = _read_owed(db)
        if owed is None:
            return False
        if owed.resume_at is not None and owed.resume_at > clock():
            wait = owed.resume_at - clock()
            logger.info(
                "Market-data catch-up: waiting %s, until %s UTC, before resuming",
                _minutes(wait),
                owed.resume_at.isoformat(timespec="seconds"),
            )
            sleep(wait.total_seconds())
        with session_factory() as db:
            claim = _claim(db, clock())
        if claim is None:
            return False
        if claim == "held":
            logger.info("Market-data catch-up: running in another process; checking again later")
            sleep(LEASE_RETRY_SECONDS)
            continue
        outcome = _run_pass(session_factory, sleep, chunk_size, delay, clock)
        if outcome == FINISHED:
            return True
        if outcome == STOPPED:
            return False


def _run_pass(
    session_factory: SessionFactory, sleep: Sleep, chunk_size: int, delay: float, clock: Clock
) -> str:
    """Holding the lease, work through what's left of the current pass.
    Returns FINISHED, WAITING (it set a wait and released the lease) or
    STOPPED."""
    try:
        with session_factory() as db:
            row = db.get(MarketDataState, STATE_ID)
            cursor = row.catch_up_cursor
            throttles = row.catch_up_throttle_count or 0
            attempts = row.catch_up_attempts or 0
            failures = row.catch_up_failures or 0
            last_error = row.catch_up_last_error
            items = catch_up_items(db)
            if not cursor:
                # A new pass: its failures start from none.
                failures, last_error = 0, None
                _set(
                    db,
                    catch_up_failures=0,
                    catch_up_last_error=None,
                    catch_up_retry_at=None,
                )
        total = len(items)
        if cursor:
            kind, _, key = cursor.partition(":")
            done = _order(kind, key)
            items = [i for i in items if i.order > done]
            logger.info("Market-data catch-up: resuming after %s, %d left", cursor, len(items))
        else:
            logger.info("Market-data catch-up: starting, %d instruments and currencies", total)

        chunks = [items[i : i + chunk_size] for i in range(0, len(items), chunk_size)]
        stored_total = 0
        for n, chunk in enumerate(chunks, start=1):
            if n > 1:
                sleep(delay)
            with session_factory() as db:
                result = track_chunk(db, chunk)
                if result.throttle is not None:
                    throttles += 1
                    wait = backoff(throttles)
                    until = clock() + wait
                    _set(
                        db,
                        catch_up_heartbeat_at=None,
                        catch_up_throttle_count=throttles,
                        catch_up_rate_limited_until=_aware(until),
                        catch_up_last_error=_truncate(f"rate limited: {result.throttle}"),
                    )
                    logger.warning(
                        "Market-data catch-up: the source is rate-limiting (%s); stopped at the chunk "
                        "from %s, resuming in %s (until %s UTC, throttle %d in a row)",
                        result.throttle,
                        chunk[0].cursor,
                        _minutes(wait),
                        until.isoformat(timespec="seconds"),
                        throttles,
                    )
                    return WAITING
                failures += len(result.errors)
                for key, reason in result.errors.items():
                    last_error = _truncate(f"{key}: {reason}")
                    logger.warning(
                        "Market-data catch-up: %s couldn't be brought up to date: %s", key, reason
                    )
                throttles = 0
                _set(
                    db,
                    catch_up_cursor=chunk[-1].cursor,
                    catch_up_heartbeat_at=clock(),
                    catch_up_failures=failures,
                    catch_up_last_error=last_error,
                    catch_up_throttle_count=0,
                    catch_up_rate_limited_until=None,
                )
            stored_total += result.stored
            logger.info(
                "Market-data catch-up: chunk %d/%d done (up to %s), %d rows stored",
                n,
                len(chunks),
                chunk[-1].cursor,
                result.stored,
            )

        attempts += 1
        with session_factory() as db:
            if too_many_failures(failures, total) and attempts < MAX_ATTEMPTS:
                wait = backoff(attempts)
                until = clock() + wait
                _set(
                    db,
                    catch_up_cursor=None,
                    catch_up_heartbeat_at=None,
                    catch_up_attempts=attempts,
                    catch_up_retry_at=_aware(until),
                )
                logger.warning(
                    "Market-data catch-up: pass %d of %d left %d of %d behind (last: %s); "
                    "starting over in %s (until %s UTC)",
                    attempts,
                    MAX_ATTEMPTS,
                    failures,
                    total,
                    last_error,
                    _minutes(wait),
                    until.isoformat(timespec="seconds"),
                )
                return WAITING
            _set(
                db,
                catch_up_requested_at=None,
                catch_up_cursor=None,
                catch_up_heartbeat_at=None,
                catch_up_finished_at=clock(),
                catch_up_attempts=attempts,
                catch_up_throttle_count=0,
                catch_up_rate_limited_until=None,
                catch_up_retry_at=None,
            )
    except Exception:
        logger.exception("Market-data catch-up: stopped; it resumes at the next startup")
        try:
            with session_factory() as db:
                _release(db)
        except Exception:
            logger.exception("Market-data catch-up: couldn't release its lease")
        return STOPPED
    if failures and too_many_failures(failures, total):
        logger.warning(
            "Market-data catch-up: finished after %d passes with %d of %d still behind "
            "(last: %s); they catch up when next tracked",
            attempts,
            failures,
            total,
            last_error,
        )
    logger.info(
        "Market-data catch-up: finished, %d rows stored, %d failures", stored_total, failures
    )
    return FINISHED
