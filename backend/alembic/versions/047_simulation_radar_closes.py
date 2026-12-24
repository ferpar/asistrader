"""Simulations: stored Radars keep each card's closes (#156)

A stored Simulation Radar's cards now carry their window's closes, which
the MCP server's `get_bars` serves rebased without reading market data.
Radars stored before have none, so they are dropped: they are a stored view
of the bars, and the `simulation` worker stores them again when a
Simulation reads them (a pending Radar's read queues it).

Downgrade does nothing: the closes are an extra field older code ignores.

Revision ID: 047
Revises: 046
"""

from typing import Sequence, Union

from alembic import op

revision: str = "047"
down_revision: Union[str, None] = "046"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("DELETE FROM simulation_radars")


def downgrade() -> None:
    pass
