"""The procrastinate app: AsisTrader's Postgres-backed job queue (ADR 0008).

The api and the workers all import `app`. The api opens it (synchronously,
in its lifespan) to defer jobs from its request threads; two workers run it,
each on its own queues:

    procrastinate --app=asistrader.queue.app worker --queues=default,builtin
    procrastinate --app=asistrader.queue.app worker --queues=simulation

The first (compose's `worker`) runs the Vigor history, Split Adjustments and
queue maintenance; the second (`simulation-worker`) only the Simulations'
jobs (a past date's Radar, a Reveal, the daily ride of stale Simulations).
The dedicated Simulation worker is a deliberate decision (ADR 0011): a Player's step never waits behind the hourly Vigor
recompute, accepting that a Radar job can run alongside one on the 2 GB host
(one more container with the backend's footprint, and both jobs' memory at
once). Both workers defer the periodic tasks; procrastinate records each
periodic defer once, so they never run twice.

The queue's tables live in AsisTrader's own database and are created by
Alembic (`alembic upgrade head`), through procrastinate's bundled Alembic
revisions, which migration 039 merges into AsisTrader's history. The tasks
are in `asistrader.tasks`.
"""

import re

from procrastinate import App, PsycopgConnector, RetryStrategy

from asistrader.db.database import DATABASE_URL

# Failed jobs retry with exponential backoff: waits of 4, 16, 64, 256, 1024 s
# (about 23 minutes in all) before the job is marked failed.
DEFAULT_RETRY = RetryStrategy(max_attempts=5, exponential_wait=4)


def conninfo(database_url: str) -> str:
    """DATABASE_URL as psycopg 3 takes it: a SQLAlchemy URL may name its
    driver (`postgresql+psycopg2://`), which libpq doesn't understand."""
    return re.sub(r"^postgres(?:ql)?\+[^:]+://", "postgresql://", database_url)


app = App(
    connector=PsycopgConnector(
        conninfo=conninfo(DATABASE_URL),
        # Small pool: per process, a worker with concurrency 1 or an api
        # process that only defers jobs. Each of the two workers has its own
        # pool; their LISTEN connections are separate from it.
        min_size=1,
        max_size=4,
    ),
    import_paths=["asistrader.tasks"],
    worker_defaults={
        # One job at a time per worker: the host has 2 GB and a full Vigor
        # history recompute holds a year of every series' closes. With the
        # Simulation worker, at most two jobs run at once (one per worker).
        "concurrency": 1,
    },
)
