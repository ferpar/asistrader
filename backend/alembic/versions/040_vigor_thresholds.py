"""Vigor Thresholds: what a user's Grades compare Vigor against

Adds `vigor_thresholds`: per user, for one Portfolio or one Basket, a base
(`fixed_50` or `average`) and a margin. No row means 50 ± 0, so nothing is
backfilled.

Revision ID: 040
Revises: 039
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "040"
down_revision: Union[str, None] = "039"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "vigor_thresholds",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "portfolio_id",
            sa.Integer(),
            sa.ForeignKey("portfolios.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column(
            "basket_id",
            sa.Integer(),
            sa.ForeignKey("baskets.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("base", sa.String(length=16), nullable=False),
        sa.Column("margin", sa.Float(), nullable=False, server_default="0"),
        sa.CheckConstraint(
            "(portfolio_id IS NULL) <> (basket_id IS NULL)",
            name="ck_vigor_thresholds_one_scope",
        ),
        sa.CheckConstraint(
            "base IN ('fixed_50', 'average')", name="ck_vigor_thresholds_base"
        ),
        sa.CheckConstraint(
            "margin >= 0 AND margin <= 50", name="ck_vigor_thresholds_margin"
        ),
        sa.UniqueConstraint(
            "user_id", "portfolio_id", name="uq_vigor_thresholds_user_portfolio"
        ),
        sa.UniqueConstraint(
            "user_id", "basket_id", name="uq_vigor_thresholds_user_basket"
        ),
    )


def downgrade() -> None:
    op.drop_table("vigor_thresholds")
