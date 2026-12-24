"""Simulations: Selection Rules and Backtests (#159)

Adds `selection_rules` (a user's Radar Preset, top N and rebalance cadence,
soft-deleted so its Backtests keep their Player's name), the Simulation's
Player as a Selection Rule (`simulations.selection_rule_id`; at most one of
it and `api_key_id`), and `simulation_backtests`: each Backtest's rule as it
ran (its Preset's name and config, N and cadence).

Downgrade deletes the Backtests (with their Simulated Portfolios) and drops
the rest.

Revision ID: 048
Revises: 047
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "048"
down_revision: Union[str, None] = "047"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "selection_rules",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column(
            "preset_id", sa.Integer(), sa.ForeignKey("radar_preset.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("top_n", sa.Integer(), nullable=False),
        sa.Column("rebalance_sessions", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_selection_rules_user_id", "selection_rules", ["user_id"])
    op.create_index(
        "uq_selection_rules_user_live_name",
        "selection_rules",
        ["user_id", "name"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
        sqlite_where=sa.text("deleted_at IS NULL"),
    )

    op.add_column(
        "simulations",
        sa.Column(
            "selection_rule_id",
            sa.Integer(),
            sa.ForeignKey("selection_rules.id", name="fk_simulations_selection_rule_id"),
            nullable=True,
        ),
    )
    op.create_index("ix_simulations_selection_rule_id", "simulations", ["selection_rule_id"])
    op.create_check_constraint(
        "ck_simulations_one_player", "simulations", "api_key_id IS NULL OR selection_rule_id IS NULL"
    )

    op.create_table(
        "simulation_backtests",
        sa.Column(
            "simulation_id",
            sa.Integer(),
            sa.ForeignKey("simulations.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("preset_name", sa.String(), nullable=False),
        sa.Column("preset_config", sa.JSON(), nullable=False),
        sa.Column("top_n", sa.Integer(), nullable=False),
        sa.Column("rebalance_sessions", sa.Integer(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("simulation_backtests")
    # A Backtest has no Player without its rule: delete them, then their
    # Simulated Portfolios (whose Transactions cascade).
    portfolios = sa.text(
        "SELECT portfolio_id FROM simulations WHERE selection_rule_id IS NOT NULL AND portfolio_id IS NOT NULL"
    )
    bind = op.get_bind()
    ids = [row[0] for row in bind.execute(portfolios)]
    op.execute("DELETE FROM simulations WHERE selection_rule_id IS NOT NULL")
    if ids:
        bind.execute(
            sa.text("DELETE FROM portfolio_transactions WHERE portfolio_id IN :ids").bindparams(
                sa.bindparam("ids", expanding=True)
            ),
            {"ids": ids},
        )
        bind.execute(
            sa.text("DELETE FROM portfolios WHERE id IN :ids").bindparams(sa.bindparam("ids", expanding=True)),
            {"ids": ids},
        )
    op.drop_constraint("ck_simulations_one_player", "simulations", type_="check")
    op.drop_index("ix_simulations_selection_rule_id", table_name="simulations")
    op.drop_column("simulations", "selection_rule_id")
    op.drop_index("uq_selection_rules_user_live_name", table_name="selection_rules")
    op.drop_index("ix_selection_rules_user_id", table_name="selection_rules")
    op.drop_table("selection_rules")
