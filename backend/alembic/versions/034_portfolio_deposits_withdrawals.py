"""portfolio deposits and withdrawals

Deposits and Withdrawals (GLOSSARY.md, ADR 0007) are Portfolio Transactions
that move money into and out of Cash: a dated `amount` in the Portfolio's
currency with an optional `note`, and no instrument. So `ticker` becomes
nullable and `amount` and `note` are added. `kind` is a String(10) and already
fits "deposit" and "withdrawal".

Downgrading deletes every Deposit and Withdrawal, since the old schema can't
hold them.

Revision ID: 034
Revises: 033
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "034"
down_revision: Union[str, None] = "033"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "portfolio_transactions", sa.Column("amount", sa.Numeric(28, 10), nullable=True)
    )
    op.add_column("portfolio_transactions", sa.Column("note", sa.String(200), nullable=True))
    op.alter_column("portfolio_transactions", "ticker", existing_type=sa.String(), nullable=True)


def downgrade() -> None:
    op.execute("DELETE FROM portfolio_transactions WHERE kind IN ('deposit', 'withdrawal')")
    op.alter_column("portfolio_transactions", "ticker", existing_type=sa.String(), nullable=False)
    op.drop_column("portfolio_transactions", "note")
    op.drop_column("portfolio_transactions", "amount")
