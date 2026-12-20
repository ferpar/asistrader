---
status: accepted
---

# Background jobs run on procrastinate, in AsisTrader's own database

The Vigor history (ADR 0006) has to be refreshed on a clock and after writes that change its inputs, and none of that may happen inside a user's request: when the BCR and TTRR reads refreshed their scope first, a data change made them recompute every series inline, and they timed out on the 2-CPU production host. So AsisTrader gets a job queue and a worker, as Tickbase did (Tickbase ADR 0001): procrastinate, a task queue that lives in AsisTrader's existing Postgres. The worker is the backend's image with another command (`procrastinate --app=asistrader.queue.app worker`), so there is no new service to host besides that container, and the schedule lives in the code (`asistrader/tasks.py`), not in the hosting provider.

What runs there:

- **Every hour** (`15 * * * *`), the Vigor history refresh of every series, the same as `python -m asistrader.cli.vigor_history`. It is cheap when nothing changed, and running hourly picks up Tickbase's Nightly Run whenever it lands, with no coupling to its timing.
- **After a write** that changes a series' inputs (a Basket created, copied or imported, a member added or removed, a Portfolio created, a Transaction recorded, edited, deleted or imported), a refresh of just the series it changed, and of the instruments a Transaction trades (TTRR ranks them). It is queued after the write commits. A failure to queue it is logged and never fails the write: the hourly run catches up.
- Queue maintenance, as in Tickbase: stalled jobs re-queued every 10 minutes, finished jobs pruned after a week.

**Reads never compute.** BCR and TTRR serve only what is stored. A series not computed yet (a new Basket, an instrument first bought) is reported `pending` until its job runs, and one whose inputs changed keeps its stored days until then.

## Job-safety rules

- **The database is the checkpoint.** A refresh works out what is stale from what is stored (ADR 0006's fingerprints), so re-running one, or losing one, is harmless.
- **Vigor history jobs never overlap.** They share one procrastinate lock (`vigor_history`, mutex mode, so a job waiting for its retry doesn't hold the others back), and each has a queueing lock (`refresh_vigor_history`, or one per series), so duplicates waiting in the queue collapse into one.
- **A series refresh retries with exponential backoff** (5 attempts, about 23 minutes in all: Tickbase down in service mode). The hourly run doesn't retry: the next hour is its retry.
- **One job at a time** (`concurrency=1`), to stay within the host's memory.

## Considered Options

- **Coolify Scheduled Tasks** running the CLI: what ADR 0006 first planned. It was never configured, it puts the schedule in the hosting provider rather than in the repository, and it has no queue for the per-series refreshes writes need, nor retries.
- **Compute on read** (refresh the scope before reading): always fresh, but a single change made a read recompute every series and time out. Vigor history isn't dynamic, so it shouldn't be computed on the fly.
- **Celery + Redis**, **Temporal**: rejected for the reasons in Tickbase ADR 0001 (another service and its memory, for a handful of jobs).
- **A thread in the API process** (like the market-data catch-up): no persistence across restarts, and it competes with requests for the API's CPU and memory.

## Consequences

- The queue's tables are created by Alembic through procrastinate's bundled revision branch (`alembic.ini`'s `version_locations`), which migration 039 merges, so `alembic upgrade head` still applies everything on backend start. Upgrading procrastinate can add revisions to its branch: that makes two heads (`tests/test_migrations/test_alembic_heads.py` fails), and needs a new merge revision.
- procrastinate's connector needs psycopg 3, installed alongside psycopg2, which SQLAlchemy keeps using.
- The API opens the queue synchronously at startup: its routes are sync and defer from their threads.
- A deploy runs one more container (`worker`), with its own copy of the backend's memory footprint.
- A job's result can't be awaited by a request, so a series computed by a job shows up on the next read, not on the write's response.
