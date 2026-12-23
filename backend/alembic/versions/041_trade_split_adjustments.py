"""Split Adjustments: a Trade rewritten once for a Split it crosses (#136)

Adds `trade_split_adjustments` (one row per Trade and Split, ADR 0009), the
`SPLIT` exit type for a Trade a Split paid out in full, and the `split`
alert kind for its dismissible notice.

Revision ID: 041
Revises: 040
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "041"
down_revision: Union[str, None] = "040"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("ALTER TYPE exittype ADD VALUE IF NOT EXISTS 'SPLIT'")
        op.execute("ALTER TYPE alertkind ADD VALUE IF NOT EXISTS 'split'")
    op.create_table(
        "trade_split_adjustments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "trade_id",
            sa.Integer(),
            sa.ForeignKey("trades.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("split_date", sa.Date(), nullable=False),
        sa.Column("ratio", sa.Numeric(28, 10), nullable=False),
        sa.Column("spin_off", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("outcome", sa.String(16), nullable=False),
        sa.Column("before", sa.JSON(), nullable=False),
        sa.Column("after", sa.JSON(), nullable=False),
        sa.Column("cash_units", sa.Float(), nullable=True),
        sa.Column("cash_price", sa.Float(), nullable=True),
        sa.Column("cash_date", sa.Date(), nullable=True),
        sa.Column(
            "cash_event_id",
            sa.Integer(),
            sa.ForeignKey("fund_events.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("applied_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("trade_id", "split_date", name="uq_trade_split_adjustments_trade_split"),
    )


def downgrade() -> None:
    # The enum values stay: PostgreSQL can't drop one, and nothing uses them
    # once the table is gone (a Trade closed as `SPLIT` keeps its exit type).
    op.drop_table("trade_split_adjustments")
