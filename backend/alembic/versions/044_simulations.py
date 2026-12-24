"""Simulations: their settings, their Blind aliases and the stored Radars (#153)

Adds `simulations` (a Player's Simulation, ADR 0011), `simulation_instruments`
(a Blind Simulation's alias and rebasing close per instrument) and
`simulation_radars` (a past date's Radar cards in one currency, written by the
`simulation` worker).

Revision ID: 044
Revises: 043
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "044"
down_revision: Union[str, None] = "043"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

simulation_mode = sa.Enum("blind", "named", name="simulationmode")
simulation_status = sa.Enum("active", name="simulationstatus")


def upgrade() -> None:
    op.create_table(
        "simulations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("api_key_id", sa.Integer(), sa.ForeignKey("api_keys.id"), nullable=True),
        sa.Column("mode", simulation_mode, nullable=False),
        sa.Column("status", simulation_status, nullable=False, server_default="active"),
        sa.Column("horizon_months", sa.Integer(), nullable=False),
        sa.Column("benchmark", sa.String(), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("capital", sa.Numeric(28, 10), nullable=False),
        sa.Column("fee", sa.Numeric(12, 8), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("simulation_date", sa.Date(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_simulations_user_id", "simulations", ["user_id"])
    op.create_index("ix_simulations_api_key_id", "simulations", ["api_key_id"])
    op.create_table(
        "simulation_instruments",
        sa.Column(
            "simulation_id",
            sa.Integer(),
            sa.ForeignKey("simulations.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("kind", sa.String(16), primary_key=True),
        sa.Column("symbol", sa.String(), primary_key=True),
        sa.Column("alias", sa.Integer(), nullable=True),
        sa.Column("base", sa.Float(), nullable=True),
        sa.Column("base_day", sa.Date(), nullable=False),
        sa.UniqueConstraint("simulation_id", "kind", "alias", name="uq_simulation_instruments_alias"),
    )
    op.create_table(
        "simulation_radars",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("instruments", sa.JSON(), nullable=False),
        sa.Column("benchmarks", sa.JSON(), nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("day", "currency", name="uq_simulation_radars_day_currency"),
    )


def downgrade() -> None:
    op.drop_table("simulation_radars")
    op.drop_table("simulation_instruments")
    op.drop_index("ix_simulations_api_key_id", table_name="simulations")
    op.drop_index("ix_simulations_user_id", table_name="simulations")
    op.drop_table("simulations")
    simulation_status.drop(op.get_bind(), checkfirst=True)
    simulation_mode.drop(op.get_bind(), checkfirst=True)
