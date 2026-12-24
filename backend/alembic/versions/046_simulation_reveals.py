"""Simulations: the Reveal (#155)

Adds the `revealed` and `reveal_failed` Simulation statuses (its Reveal is
stored, or couldn't be computed) and `simulation_reveals`: each Reveal's
scores against the baselines as JSON, with the scoring method's version and
the Player's distinct instruments bought, or why it failed.

Downgrade drops the Reveals and sets `revealed` and `reveal_failed`
Simulations back to `revealing`; the enum values stay (Postgres can't drop
one).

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
        # Not used in this transaction, so Postgres 12+ allows them inside one.
        op.execute("ALTER TYPE simulationstatus ADD VALUE IF NOT EXISTS 'revealed'")
        op.execute("ALTER TYPE simulationstatus ADD VALUE IF NOT EXISTS 'reveal_failed'")

    op.create_table(
        "simulation_reveals",
        sa.Column(
            "simulation_id",
            sa.Integer(),
            sa.ForeignKey("simulations.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("method_version", sa.Integer(), nullable=False),
        sa.Column("instruments_bought", sa.Integer(), nullable=True),
        sa.Column("scores", sa.JSON(), nullable=True),
        sa.Column("failure", sa.Text(), nullable=True),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("simulation_reveals")
    op.execute("UPDATE simulations SET status = 'revealing' WHERE status IN ('revealed', 'reveal_failed')")
