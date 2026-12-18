"""add convictions table

Conviction is a user's own -2..+2 rating of an instrument (GLOSSARY.md),
belonging to the user and the instrument rather than a Portfolio or Holding.
Every change appends a dated row; the latest row is the current Conviction,
and clearing it is a row with no value.

Revision ID: 032
Revises: 031
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "032"
down_revision: Union[str, None] = "031"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "convictions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("symbol", sa.String(), sa.ForeignKey("tickers.symbol"), nullable=False),
        sa.Column("value", sa.SmallInteger(), nullable=True),
        sa.Column("set_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "value IS NULL OR (value >= -2 AND value <= 2)",
            name="ck_convictions_value_range",
        ),
    )
    op.create_index("ix_convictions_user_symbol", "convictions", ["user_id", "symbol"])


def downgrade() -> None:
    op.drop_index("ix_convictions_user_symbol", table_name="convictions")
    op.drop_table("convictions")
