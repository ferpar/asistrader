"""The procrastinate app: AsisTrader's Postgres-backed job queue (ADR 0008).

The api and the worker both import `app`. The api opens it (synchronously,
in its lifespan) to defer jobs from its request threads; the worker runs it:

    procrastinate --app=asistrader.queue.app worker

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
        # Small pool: one worker with concurrency 1, or an api process that only
        # defers jobs. The worker's LISTEN connection is separate from the pool.
        min_size=1,
        max_size=4,
    ),
    import_paths=["asistrader.tasks"],
    worker_defaults={
        # One job at a time: the host has 2 GB and a full Vigor history
        # recompute holds a year of every series' closes.
        "concurrency": 1,
    },
)
