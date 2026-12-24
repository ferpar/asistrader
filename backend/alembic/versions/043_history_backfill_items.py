"""History backfill items: progress of the Simulations' backfill to 2015 (#149)

Adds `history_backfill_items`, one row per instrument or currency the
backfill (`python -m asistrader.cli.simulation_history backfill`) has tracked
through Coverage, so a rerun resumes where it stopped.

Revision ID: 043
Revises: 042
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "043"
down_revision: Union[str, None] = "042"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "history_backfill_items",
        sa.Column("kind", sa.String(16), primary_key=True),
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("since", sa.Date(), nullable=False),
        sa.Column("tracked_at", sa.DateTime(), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_table("history_backfill_items")
