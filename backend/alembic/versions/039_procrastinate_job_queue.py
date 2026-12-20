"""Job queue: merge procrastinate's schema branch (ADR 0008)

procrastinate's tables, functions and types (`procrastinate_jobs`,
`procrastinate_periodic_defers`, ...) come from the Alembic revisions it
ships (`procrastinate.contrib.alembic:versions`, listed in alembic.ini's
`version_locations`). They form a branch of their own; this revision merges
it into AsisTrader's history, so `alembic upgrade head` (one head) applies
both: on an existing database, procrastinate's branch, then this.

Upgrading procrastinate may add revisions on top of `procrastinate_0043`.
That makes two heads again (`tests/test_migrations/test_alembic_heads.py`
fails): add a merge revision like this one, down from the previous head and
procrastinate's new one.

Revision ID: 039
Revises: 038, procrastinate_0043
"""

from typing import Sequence, Union

revision: str = "039"
down_revision: Union[str, Sequence[str], None] = ("038", "procrastinate_0043")
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
