"""remember which adapter last served Coverage

Adds `market_data_state`: one row recording the Coverage adapter at the last
startup and the catch-up owed after switching back to Yahoo mode (ADR 0005).
Created empty: the first startup records its adapter and owes no catch-up.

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
    )


def downgrade() -> None:
    op.drop_table("market_data_state")
