"""Simulations: the Reveal (#155)

Adds the `revealed` Simulation status (its Reveal is stored) and
`simulation_reveals`: each revealed Simulation's scores against the
baselines, as JSON.

Downgrade drops the Reveals and sets `revealed` Simulations back to
`revealing`; the enum value stays (Postgres can't drop one).

Revision ID: 046
Revises: 045
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "046"
down_revision: Union[str, None] = "045"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        # Not used in this transaction, so Postgres 12+ allows it inside one.
        op.execute("ALTER TYPE simulationstatus ADD VALUE IF NOT EXISTS 'revealed'")

    op.create_table(
        "simulation_reveals",
        sa.Column(
            "simulation_id",
            sa.Integer(),
            sa.ForeignKey("simulations.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("scores", sa.JSON(), nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("simulation_reveals")
    op.execute("UPDATE simulations SET status = 'revealing' WHERE status = 'revealed'")
