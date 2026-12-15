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
    worker finds the lease held and waits instead of running it again. When
    it finishes, nothing is owed until the next switch.

Progress is logged at INFO by this module's logger ("Market-data
catch-up: ..."), made visible under uvicorn by `on_app_startup`.
"""

import logging
import sys
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from asistrader import market_data
from asistrader.db.database import SessionLocal
from asistrader.market_data.config import MarketDataConfig
from asistrader.models.db import Benchmark, FxRate, MarketDataState, Ticker
from asistrader.services import finished_bars

logger = logging.getLogger(__name__)

YAHOO = "yahoo"
STATE_ID = 1

# Instruments and currencies tracked per chunk, and the pause between chunks.
# The same pacing as the force-refresh bulk path
# (`market_data_service.BULK_HISTORY_CHUNK_SIZE`/`..._DELAY_SECONDS`): Yahoo
# throttles around ~50 calls in quick succession, and tracking an instrument
# is one call for its gap (plus one more when it restates).
CHUNK_SIZE = 20
CHUNK_DELAY_SECONDS = 2.0

# A running catch-up stamps its lease after every chunk; a lease this old
# belongs to a process that died (a restart mid-way), and is taken over.
LEASE_SECONDS = 5 * 60
# How often a process that found the lease held checks it again.
LEASE_RETRY_SECONDS = 60.0

# An instrument without stored bars (e.g. added while another adapter served
# Coverage) is tracked this far back, like a user without trades on login.
DEFAULT_LOOKBACK_DAYS = 365

Sleep = Callable[[float], None]
SessionFactory = Callable[[], Session]
Runner = Callable[[Callable[[], None]], None]


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


# ── Recording the adapter (every startup) ──


def record_coverage_adapter(db: Session, adapter: str) -> bool:
    """Record that `adapter` serves Coverage from now on, and say whether a
    catch-up is owed (only ever in Yahoo mode).

    A switch to Yahoo from any other adapter owes one; it's detected by a
    conditional update, so of several workers starting at once only one
    sees the switch. Switching away from Yahoo drops an unfinished catch-up:
    the next switch back owes a fresh one.
    """
    now = _now()
    state = MarketDataState.__table__
    if adapter == YAHOO:
        switched = db.execute(
            update(state)
            .where(state.c.id == STATE_ID, state.c.coverage_adapter != YAHOO)
            .values(
                coverage_adapter=YAHOO,
                recorded_at=now,
                catch_up_requested_at=now,
                catch_up_cursor=None,
                catch_up_heartbeat_at=None,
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
) -> bool:
    """Record the Coverage adapter and, if a catch-up is owed, hand it to
    `runner`, returning straight away. Returns whether one was handed over."""
    with session_factory() as db:
        owed = record_coverage_adapter(db, adapter)
    if owed:
        runner(lambda: run_catch_up(session_factory, sleep=sleep))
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


@dataclass(frozen=True)
class Item:
    """One instrument (`kind` "symbol") or currency to track, from `since`."""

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
    return (0 if kind == "symbol" else 1, key)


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
    items = [Item("symbol", s, bounds[s.upper()].earliest or fallback) for s in symbols]
    first_rates = db.execute(
        select(FxRate.currency, func.min(FxRate.date)).group_by(FxRate.currency)
    ).all()
    items += [Item("currency", c, since) for c, since in sorted(first_rates)]
    return items


def _track_chunk(db: Session, chunk: Sequence[Item]) -> tuple[int, dict[str, str]]:
    """Track a chunk, one `track` call per (kind, since). Returns the rows
    stored and the failures."""
    groups: dict[tuple[str, date], list[str]] = {}
    for item in chunk:
        groups.setdefault((item.kind, item.since), []).append(item.key)
    coverage = market_data.coverage(db)
    stored = 0
    errors: dict[str, str] = {}
    for (kind, since), keys in groups.items():
        if kind == "symbol":
            report = coverage.track(keys, [], since)
        else:
            report = coverage.track([], keys, since)
        stored += sum(s.stored for s in (*report.symbols.values(), *report.currencies.values()))
        errors.update(report.errors)
    return stored, errors


def _claim(db: Session) -> str | None:
    """Take the catch-up's lease. Returns "claimed", "held" (another process
    is running it) or None (nothing is owed)."""
    now = _now()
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


def _save_progress(db: Session, cursor: str) -> None:
    db.execute(
        update(MarketDataState.__table__)
        .where(MarketDataState.id == STATE_ID)
        .values(catch_up_cursor=cursor, catch_up_heartbeat_at=_now())
    )
    db.commit()


def _finish(db: Session) -> None:
    db.execute(
        update(MarketDataState.__table__)
        .where(MarketDataState.id == STATE_ID)
        .values(
            catch_up_requested_at=None,
            catch_up_cursor=None,
            catch_up_heartbeat_at=None,
            catch_up_finished_at=_now(),
        )
    )
    db.commit()


def _release(db: Session) -> None:
    """Give up the lease, keeping the progress, so the next startup resumes
    straight away."""
    db.execute(
        update(MarketDataState.__table__)
        .where(MarketDataState.id == STATE_ID)
        .values(catch_up_heartbeat_at=None)
    )
    db.commit()


def run_catch_up(
    session_factory: SessionFactory,
    sleep: Sleep = time.sleep,
    chunk_size: int = CHUNK_SIZE,
    delay: float = CHUNK_DELAY_SECONDS,
) -> bool:
    """Run the owed catch-up to the end, resuming after its cursor. Returns
    whether this call finished it (False when nothing was owed, or it
    stopped).

    Waits while another process holds a fresh lease, and returns once that
    process has finished it. A failure that stops the catch-up (not a Symbol
    or currency the source couldn't bring up to date: those are logged and
    left to their next tracking) releases the lease and leaves it owed, to
    resume at the next startup.
    """
    while True:
        with session_factory() as db:
            claim = _claim(db)
        if claim is None:
            return False
        if claim == "claimed":
            break
        logger.info("Market-data catch-up: running in another process; checking again later")
        sleep(LEASE_RETRY_SECONDS)

    try:
        with session_factory() as db:
            cursor = db.scalar(
                select(MarketDataState.catch_up_cursor).where(MarketDataState.id == STATE_ID)
            )
            items = catch_up_items(db)
        if cursor:
            kind, _, key = cursor.partition(":")
            done = _order(kind, key)
            items = [i for i in items if i.order > done]
            logger.info("Market-data catch-up: resuming after %s, %d left", cursor, len(items))
        else:
            logger.info("Market-data catch-up: starting, %d instruments and currencies", len(items))

        chunks = [items[i : i + chunk_size] for i in range(0, len(items), chunk_size)]
        total_stored = 0
        total_errors = 0
        for n, chunk in enumerate(chunks, start=1):
            if n > 1:
                sleep(delay)
            with session_factory() as db:
                stored, errors = _track_chunk(db, chunk)
                _save_progress(db, chunk[-1].cursor)
            total_stored += stored
            total_errors += len(errors)
            for key, reason in errors.items():
                logger.warning("Market-data catch-up: %s couldn't be brought up to date: %s", key, reason)
            logger.info(
                "Market-data catch-up: chunk %d/%d done (up to %s), %d rows stored",
                n,
                len(chunks),
                chunk[-1].cursor,
                stored,
            )
        with session_factory() as db:
            _finish(db)
    except Exception:
        logger.exception("Market-data catch-up: stopped; it resumes at the next startup")
        try:
            with session_factory() as db:
                _release(db)
        except Exception:
            logger.exception("Market-data catch-up: couldn't release its lease")
        return False
    logger.info(
        "Market-data catch-up: finished, %d rows stored, %d failures", total_stored, total_errors
    )
    return True
