"""Simulations: stored Radars carry each card's Clean Momentum (#175)

A stored Simulation Radar's cards now carry Clean Momentum. Radars stored
before have none, and it can't be worked out from what they hold (it reads
adjusted closes), so they are dropped, as 047 did: they are a stored view of
the bars, and the `simulation` worker stores them again when a Simulation
reads them (a pending Radar's read queues it) or a Backtest's step needs them.

Downgrade does nothing: it is an extra field older code ignores.

Revision ID: 049
Revises: 048
"""

from typing import Sequence, Union

from alembic import op

revision: str = "049"
down_revision: Union[str, None] = "048"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("DELETE FROM simulation_radars")


def downgrade() -> None:
    pass
