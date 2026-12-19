"""Basket Style: the economic behaviour a Basket bets on

Adds the nullable `baskets.style` (a BasketStyle value: growth, defensive,
cyclical, commodities or financial). Existing Baskets start without one;
the Curated seed sets the Curated ones' on its next run.

Revision ID: 038
Revises: 037
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "038"
down_revision: Union[str, None] = "037"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("baskets", sa.Column("style", sa.String(length=16), nullable=True))


def downgrade() -> None:
    op.drop_column("baskets", "style")
