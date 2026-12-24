"""Background tasks run by the worker (ADR 0008): the hourly Vigor history
refresh, the refresh of the series a write changed, the hourly Split
Adjustments of live Trades, and queue maintenance. And, on the `simulation`
queue run by a worker of its own, the Simulations' Radars and Reveals, the
Backtests' steps (#159), and the daily ride of Simulations left running
past their Horizon (ADR 0011).

Every Vigor history job shares one procrastinate `lock`, so no two of them
ever run at once (the hourly run and a write's refresh would otherwise
compute the same series side by side), and each has a queueing lock, so at
most one of each waits in the queue.
"""

import asyncio
import logging
import time
from collections.abc import Callable, Iterable
from datetime import date

from procrastinate import JobContext
from procrastinate.exceptions import AlreadyEnqueued
from sqlalchemy.orm import Session

from asistrader.db.database import SessionLocal
from asistrader.queue import DEFAULT_RETRY, app
from asistrader.services.vigor import history
from asistrader.services.vigor.history import RefreshReport, SeriesRef

logger = logging.getLogger(__name__)

#: Opens the session a task works in (the tests swap in theirs).
session_factory: Callable[[], Session] = SessionLocal

# Finished jobs are kept this long for inspection, then deleted. Failed jobs are
# kept until someone looks at them.
FINISHED_JOB_RETENTION_HOURS = 7 * 24

#: Every hour, at a quarter past. Cheap when nothing changed (each series only
#: settles its last week), and it picks up Tickbase's Nightly Run whenever it
#: lands, without coupling to its timing.
VIGOR_HISTORY_CRON = "15 * * * *"

#: Held by every Vigor history job, so they run one at a time. `mutex`: a job
#: waiting for a retry doesn't hold the others back.
VIGOR_HISTORY_LOCK = "vigor_history"


@app.periodic(cron="*/10 * * * *")
@app.task(queueing_lock="retry_stalled_jobs")
async def retry_stalled_jobs(timestamp: int) -> int:
    """Re-queue jobs left `doing` by a worker that stopped sending heartbeats.

    A worker killed mid-job (OOM, redeploy) leaves its job `doing` forever,
    holding the Vigor history lock; procrastinate does not reclaim it on its
    own. Re-running is safe: a refresh recomputes from what is stored.
    """
    stalled = await app.job_manager.get_stalled_jobs()
    for job in stalled:
        logger.warning("Re-queueing stalled job %s (%s)", job.id, job.task_name)
        await app.job_manager.retry_job(job)
    return len(stalled)


@app.periodic(cron="30 3 * * *")
@app.task(queueing_lock="prune_finished_jobs")
async def prune_finished_jobs(timestamp: int) -> None:
    """Delete succeeded jobs older than the retention window."""
    await app.job_manager.delete_old_jobs(nb_hours=FINISHED_JOB_RETENTION_HOURS)


# --- Vigor history (ADR 0006) ------------------------------------------------


def _summary(report: RefreshReport, seconds: float) -> str:
    text = (
        f"Vigor history through {report.end}: {len(report.backfilled)} series computed in full, "
        f"{len(report.extended)} extended, {report.rows} rows written, {report.pruned} pruned "
        f"({seconds:.1f}s)"
    )
    if report.skipped:
        text += "; skipped " + ", ".join(f"{ref} ({why})" for ref, why in report.skipped.items())
    if report.conflicts:
        text += "; written meanwhile: " + ", ".join(map(str, report.conflicts))
    return text


def run_refresh(
    series: Iterable[SeriesRef] | None = None, end: date | None = None, settle_days: int = history.SETTLE_DAYS
) -> RefreshReport:
    """`history.refresh` in a session of its own, logged."""
    started = time.monotonic()
    db = session_factory()
    try:
        report = history.refresh(db, end, None if series is None else list(series), settle_days=settle_days)
    finally:
        db.close()
    logger.info("%s", _summary(report, time.monotonic() - started))
    return report


@app.periodic(cron=VIGOR_HISTORY_CRON)
@app.task(queueing_lock="refresh_vigor_history", lock=VIGOR_HISTORY_LOCK, lock_mode="mutex")
async def refresh_vigor_history(timestamp: int | None = None) -> int:
    """Bring every instrument, Benchmark, Basket and Portfolio up to the last
    finished day, as `python -m asistrader.cli.vigor_history` does: new
    series backfilled, changed ones recomputed in full, the rest extended
    with their last week settled, deleted ones pruned. Returns the rows
    written.

    Not retried: a failed run (Tickbase down) is the next hour's to redo.
    """
    report = await asyncio.to_thread(run_refresh)
    return report.rows


@app.task(retry=DEFAULT_RETRY, lock=VIGOR_HISTORY_LOCK, lock_mode="mutex")
async def refresh_vigor_series(series: str) -> int:
    """Bring one series (`basket:3`, `portfolio:7`, `instrument:AAPL`) up to
    the last finished day after a write changed its inputs: recomputed in
    full when they changed, else only its missing days. Queued by
    `queue_vigor_refresh` with a per-series queueing lock. Returns the rows
    written."""
    report = await asyncio.to_thread(run_refresh, [SeriesRef.parse(series)], None, 0)
    return report.rows


def series_queueing_lock(ref: SeriesRef) -> str:
    return f"refresh_vigor_series:{ref}"


def queue_vigor_refresh(refs: Iterable[SeriesRef]) -> list[SeriesRef]:
    """Queue `refresh_vigor_series` for each series a committed write changed
    (call it after the commit), unless one is already waiting for it.
    Returns the series queued.

    Never raises: a write must not fail because its refresh couldn't be
    queued (the queue unreachable, the app not open). That is logged, and
    the hourly run refreshes the series anyway."""
    queued: list[SeriesRef] = []
    for ref in dict.fromkeys(refs):
        try:
            refresh_vigor_series.configure(queueing_lock=series_queueing_lock(ref)).defer(series=str(ref))
        except AlreadyEnqueued:
            continue
        except Exception:
            logger.exception("Couldn't queue a Vigor history refresh of %s; the hourly run will do it", ref)
            continue
        queued.append(ref)
    return queued


#: Every hour, at a quarter to: Splits land with Tickbase's Nightly Run.
SPLIT_ADJUSTMENTS_CRON = "45 * * * *"


def run_split_adjustments() -> int:
    """`split_adjustment_service.apply_split_adjustments` over every live
    Trade, in a session of its own. Returns the adjustments made; 0 when the
    market data can't be asked (the next hour retries)."""
    from asistrader.market_data.bars import BarsUnavailableError
    from asistrader.market_data.splits import SplitsUnavailableError
    from asistrader.models.db import Trade
    from asistrader.services import split_adjustment_service

    db = session_factory()
    try:
        trades = (
            db.query(Trade).filter(Trade.status.in_(split_adjustment_service.LIVE_STATUSES)).all()
        )
        made = split_adjustment_service.apply_split_adjustments(db, trades)
    except (SplitsUnavailableError, BarsUnavailableError):
        logger.warning("Split Adjustments: market data unavailable, next run retries", exc_info=True)
        return 0
    finally:
        db.close()
    return len(made)


@app.periodic(cron=SPLIT_ADJUSTMENTS_CRON)
@app.task(queueing_lock="apply_split_adjustments")
async def apply_split_adjustments(timestamp: int | None = None) -> int:
    """Apply every Split not yet applied to a live Trade (ADR 0009), so a
    Trade nobody opens the app for is adjusted too. Detection applies them
    as well, before it scans."""
    return await asyncio.to_thread(run_split_adjustments)


# --- Simulations (ADR 0011) --------------------------------------------------

#: Simulation jobs run on a queue of their own, with a worker of their own
#: (`procrastinate ... worker --queues=simulation`), so a Player's step never
#: waits behind the hourly Vigor refresh. The default worker doesn't take it.
SIMULATION_QUEUE = "simulation"


def run_simulation_radar(day: date, currency: str) -> bool:
    """`radar_store.compute_and_store` in a session of its own."""
    from asistrader.simulation import radar_store

    db = session_factory()
    try:
        return radar_store.compute_and_store(db, day, currency)
    finally:
        db.close()


@app.task(queue=SIMULATION_QUEUE, retry=DEFAULT_RETRY)
async def compute_simulation_radar(day: str, currency: str) -> bool:
    """Compute and store the Radar of `day` (ISO) in `currency`, shared by
    every Simulation on that date and currency; nothing when it is stored
    already. Queued by `queue_simulation_radar`. Retried on any failure
    (`DEFAULT_RETRY`), market data being unavailable the usual one; once
    the retries are spent, reading the pending Radar queues it again."""
    return await asyncio.to_thread(run_simulation_radar, date.fromisoformat(day), currency)


def simulation_radar_lock(day: date, currency: str) -> str:
    return f"compute_simulation_radar:{day.isoformat()}:{currency}"


def queue_simulation_radar(day: date, currency: str) -> bool:
    """Queue `compute_simulation_radar` for `day` in `currency` (call it after
    the commit), unless one is already waiting. Returns whether it queued.

    Never raises: the Radar stays pending, and reading it queues it again."""
    try:
        compute_simulation_radar.configure(queueing_lock=simulation_radar_lock(day, currency)).defer(
            day=day.isoformat(), currency=currency
        )
    except AlreadyEnqueued:
        return False
    except Exception:
        logger.exception("Couldn't queue the Simulation Radar of %s in %s", day, currency)
        return False
    return True


# --- The Reveal (#155) -------------------------------------------------------

#: Every day before dawn: the Simulations left running past their Horizon.
STALE_SIMULATIONS_CRON = "0 4 * * *"


def run_simulation_reveal(simulation_id: int, last_attempt: bool = False) -> bool:
    """`reveal.compute_and_store` in a session of its own. On the last
    attempt a failure is final: `reveal.mark_failed` records it (the
    Simulation becomes `reveal_failed`) instead of raising."""
    from asistrader.simulation import reveal

    db = session_factory()
    try:
        try:
            return reveal.compute_and_store(db, simulation_id)
        except Exception as e:
            db.rollback()
            if not last_attempt:
                raise
            logger.exception("The Reveal of Simulation %s failed on its last attempt", simulation_id)
            reveal.mark_failed(db, simulation_id, f"{type(e).__name__}: {e}")
            return False
    finally:
        db.close()


@app.task(queue=SIMULATION_QUEUE, retry=DEFAULT_RETRY, pass_context=True)
async def compute_simulation_reveal(context: JobContext, simulation_id: int) -> bool:
    """Compute and store a `revealing` Simulation's Reveal and make it
    `revealed`; nothing for one that isn't `revealing`. Queued by
    `queue_simulation_reveal`. Retried on any failure (`DEFAULT_RETRY`);
    when its last attempt fails too, the Simulation becomes
    `reveal_failed`, with the reason, and is never queued again."""
    last = context.job.attempts >= (DEFAULT_RETRY.max_attempts or 0)
    return await asyncio.to_thread(run_simulation_reveal, simulation_id, last)


def simulation_reveal_lock(simulation_id: int) -> str:
    return f"compute_simulation_reveal:{simulation_id}"


def queue_simulation_reveal(simulation_id: int) -> bool:
    """Queue `compute_simulation_reveal` for a Simulation (call it after the
    commit that made it `revealing`), unless one is already waiting.
    Returns whether it queued. Never raises: the Reveal stays pending, and
    reading it queues it again."""
    try:
        compute_simulation_reveal.configure(queueing_lock=simulation_reveal_lock(simulation_id)).defer(
            simulation_id=simulation_id
        )
    except AlreadyEnqueued:
        return False
    except Exception:
        logger.exception("Couldn't queue the Reveal of Simulation %s", simulation_id)
        return False
    return True


def run_stale_simulations(today: date | None = None) -> int:
    """Ride every Simulation left running past its Horizon (in calendar time
    since it started) to its Horizon, then queue the Reveal of every
    `revealing` Simulation (those, and any whose job was lost). Returns how
    many rode to their Horizon. A Simulation that can't move now (market
    data unavailable) is logged and left for the next run. And queue the
    step of every running Backtest, in case its job was lost (a step
    already done does nothing)."""
    from asistrader.simulation import backtest, clock, reveal

    db = session_factory()
    try:
        moved = 0
        for simulation in reveal.stale(db, today or date.today()):
            try:
                clock.ride_to_horizon(db, simulation)
            except Exception:
                db.rollback()
                logger.exception("Couldn't ride Simulation %s to its Horizon; the next run retries", simulation.id)
                continue
            moved += 1
        waiting = reveal.awaiting_reveal(db)
        backtests = backtest.running(db)
    finally:
        db.close()
    for simulation_id in waiting:
        queue_simulation_reveal(simulation_id)
    for simulation_id, day in backtests:
        queue_backtest_step(simulation_id, day)
    if moved or waiting or backtests:
        logger.info(
            "Stale Simulations: %d rode to their Horizon, %d Reveals queued, %d Backtests' steps queued",
            moved,
            len(waiting),
            len(backtests),
        )
    return moved


@app.periodic(cron=STALE_SIMULATIONS_CRON)
@app.task(queue=SIMULATION_QUEUE, queueing_lock="reveal_stale_simulations")
async def reveal_stale_simulations(timestamp: int | None = None) -> int:
    """Every started Simulation counts: one left running rides to its
    Horizon once that much calendar time has passed, and is revealed."""
    return await asyncio.to_thread(run_stale_simulations)


# --- Backtests (#159) ----------------------------------------------------------


def run_backtest_step(simulation_id: int, day: date, last_attempt: bool = False) -> bool:
    """`backtest.run_step` in a session of its own, then queue what follows:
    the next date's step, or at the Horizon the Reveal. On the last attempt
    a failure is final: `backtest.mark_failed` records it instead of
    raising. Returns whether the step ran."""
    from asistrader.models.db import SimulationStatus
    from asistrader.simulation import backtest

    db = session_factory()
    try:
        try:
            simulation = backtest.run_step(db, simulation_id, day)
        except Exception as e:
            db.rollback()
            if not last_attempt:
                raise
            logger.exception("Backtest %s failed on %s on its last attempt", simulation_id, day)
            backtest.mark_failed(db, simulation_id, f"{type(e).__name__}: {e}")
            return False
        if simulation is None:
            return False
        status, next_day = simulation.status, simulation.simulation_date
    finally:
        db.close()
    if status is SimulationStatus.ACTIVE:
        queue_backtest_step(simulation_id, next_day)
    elif status is SimulationStatus.REVEALING:
        queue_simulation_reveal(simulation_id)
    return True


@app.task(queue=SIMULATION_QUEUE, retry=DEFAULT_RETRY, pass_context=True)
async def backtest_step(context: JobContext, simulation_id: int, day: str) -> bool:
    """Rebalance a Backtest on `day` (ISO) and move it to its next
    rebalance date, then queue the next step or its Reveal; nothing when it
    isn't due on `day`. Queued by `queue_backtest_step`, one Backtest's
    steps one at a time (`lock`). Retried on any failure (`DEFAULT_RETRY`);
    when its last attempt fails too, the Backtest becomes `reveal_failed`."""
    last = context.job.attempts >= (DEFAULT_RETRY.max_attempts or 0)
    return await asyncio.to_thread(run_backtest_step, simulation_id, date.fromisoformat(day), last)


def queue_backtest_step(simulation_id: int, day: date) -> bool:
    """Queue `backtest_step` for a Backtest on `day` (call it after the
    commit), unless that one is already waiting. Returns whether it queued.
    Never raises: the daily `reveal_stale_simulations` queues it again."""
    try:
        backtest_step.configure(
            queueing_lock=f"backtest_step:{simulation_id}:{day.isoformat()}",
            lock=f"backtest:{simulation_id}",
        ).defer(simulation_id=simulation_id, day=day.isoformat())
    except AlreadyEnqueued:
        return False
    except Exception:
        logger.exception("Couldn't queue Backtest %s's step on %s", simulation_id, day)
        return False
    return True
