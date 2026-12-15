"""remember which adapter last served Coverage

Adds `market_data_state`: one row recording the Coverage adapter at the last
startup and the catch-up owed after switching back to Yahoo mode (ADR 0005).
Created empty: the first startup records its adapter and owes no catch-up.
The catch-up's outcome is kept on it too: its failures and last error, the
wait a rate-limiting source imposed and the retry after too many failures,
with their exponential-backoff counters.

Revision ID: 031
Revises: 030
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "031"
down_revision: Union[str, None] = "030"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "market_data_state",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("coverage_adapter", sa.String(length=32), nullable=False),
        sa.Column("recorded_at", sa.DateTime(), nullable=False),
        sa.Column("catch_up_requested_at", sa.DateTime(), nullable=True),
        sa.Column("catch_up_cursor", sa.String(), nullable=True),
        sa.Column("catch_up_heartbeat_at", sa.DateTime(), nullable=True),
        sa.Column("catch_up_finished_at", sa.DateTime(), nullable=True),
        sa.Column("catch_up_failures", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("catch_up_last_error", sa.Text(), nullable=True),
        sa.Column("catch_up_rate_limited_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("catch_up_throttle_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("catch_up_retry_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("catch_up_attempts", sa.Integer(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_table("market_data_state")
