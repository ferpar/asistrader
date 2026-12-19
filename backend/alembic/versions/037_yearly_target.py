"""users keep a Yearly Target

`user_fund_settings` gains `yearly_target`, the return a user expects within
a year as a fraction (GLOSSARY.md: Yearly Target), 0.3 (30%) by default.
Existing rows get the default; Target Pace measures Holdings against it.

Revision ID: 037
Revises: 036
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "037"
down_revision: Union[str, None] = "036"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "user_fund_settings",
        sa.Column("yearly_target", sa.Float(), nullable=False, server_default="0.3"),
    )


def downgrade() -> None:
    op.drop_column("user_fund_settings", "yearly_target")
