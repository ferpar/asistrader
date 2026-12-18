"""instrument facts: TradingView Code, ISIN and description

Tickers and benchmarks gain three more Instrument facts in their copy of
them (ADR 0004): the TradingView Code of the listing (`EXCHANGE:SYMBOL`), the
ISIN of the security and a description of the business. All nullable: they
fill in as the facts are next read from the market (a sync in service mode,
a facts lookup in Yahoo mode).

Revision ID: 033
Revises: 032
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "033"
down_revision: Union[str, None] = "032"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLES = ("tickers", "benchmarks")


def upgrade() -> None:
    for table in _TABLES:
        op.add_column(table, sa.Column("tradingview_code", sa.String(64), nullable=True))
        op.add_column(table, sa.Column("isin", sa.String(12), nullable=True))
        op.add_column(table, sa.Column("description", sa.Text(), nullable=True))


def downgrade() -> None:
    for table in _TABLES:
        op.drop_column(table, "description")
        op.drop_column(table, "isin")
        op.drop_column(table, "tradingview_code")
