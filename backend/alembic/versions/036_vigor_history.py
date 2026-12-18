"""Vigor history: daily snapshots kept as a stored view

Adds `vigor_series` (one row per instrument, Benchmark, Basket or Portfolio
whose Vigor history is stored, with the fingerprint of its inputs and the
version of Vigor's bounds it was computed with) and `vigor_snapshots` (its
Vigor on each business day). Both start empty: the first run of
`python -m asistrader.cli.vigor_history` backfills a year (ADR 0006).

Revision ID: 036
Revises: 035
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "036"
down_revision: Union[str, None] = "035"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "vigor_series",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("bounds_version", sa.String(length=16), nullable=False),
        sa.Column("first_day", sa.Date(), nullable=False),
        sa.Column("last_day", sa.Date(), nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("kind", "key", name="uq_vigor_series_kind_key"),
    )
    op.create_table(
        "vigor_snapshots",
        sa.Column(
            "series_id",
            sa.Integer(),
            sa.ForeignKey("vigor_series.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("day", sa.Date(), primary_key=True),
        sa.Column("score", sa.Float(), nullable=True),
        sa.Column("as_of", sa.Date(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("vigor_snapshots")
    op.drop_table("vigor_series")
