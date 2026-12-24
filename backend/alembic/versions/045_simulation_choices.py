"""Simulations: Simulated Portfolios, orders and the `revealing` status (#154)

Adds `portfolios.simulated` (a Simulation's Portfolio, kept apart from the
user's), so the user's Portfolio names stay unique among their own Portfolios
only (`uq_portfolios_user_name` becomes a partial unique index);
`simulations.portfolio_id`; `simulation_orders` (a Player's Buys and Sells,
pending until the clock passes their day, with their Rationale); and the
`revealing` Simulation status (reached its Horizon).

Every Simulation started before this gets its Simulated Portfolio: its
capital as one Deposit dated its start date.

Downgrade drops the Simulated Portfolios and the orders and sets
`revealing` Simulations back to `active`; the enum value stays (Postgres
can't drop one).

Revision ID: 045
Revises: 044
"""

from datetime import datetime, timezone
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "045"
down_revision: Union[str, None] = "044"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

order_side = sa.Enum("buy", "sell", name="simulationorderside")
order_status = sa.Enum("pending", "filled", "cancelled", "unfilled", name="simulationorderstatus")


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        # Not used in this transaction, so Postgres 12+ allows it inside one.
        op.execute("ALTER TYPE simulationstatus ADD VALUE IF NOT EXISTS 'revealing'")

    op.add_column(
        "portfolios",
        sa.Column("simulated", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.drop_constraint("uq_portfolios_user_name", "portfolios", type_="unique")
    op.create_index(
        "uq_portfolios_user_name",
        "portfolios",
        ["user_id", "name"],
        unique=True,
        postgresql_where=sa.text("NOT simulated"),
        sqlite_where=sa.text("NOT simulated"),
    )
    op.add_column(
        "simulations",
        sa.Column("portfolio_id", sa.Integer(), sa.ForeignKey("portfolios.id"), nullable=True),
    )
    op.create_unique_constraint("uq_simulations_portfolio_id", "simulations", ["portfolio_id"])
    op.create_table(
        "simulation_orders",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "simulation_id",
            sa.Integer(),
            sa.ForeignKey("simulations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("side", order_side, nullable=False),
        sa.Column("symbol", sa.String(), sa.ForeignKey("tickers.symbol"), nullable=False),
        sa.Column("amount", sa.Numeric(28, 10), nullable=True),
        sa.Column("units", sa.Numeric(28, 10), nullable=True),
        sa.Column("fraction", sa.Numeric(12, 10), nullable=True),
        sa.Column("rationale", sa.Text(), nullable=True),
        sa.Column("status", order_status, nullable=False, server_default="pending"),
        sa.Column("placed_on", sa.Date(), nullable=False),
        sa.Column("filled_on", sa.Date(), nullable=True),
        sa.Column(
            "transaction_id",
            sa.Integer(),
            sa.ForeignKey("portfolio_transactions.id"),
            nullable=True,
            unique=True,
        ),
        sa.Column("note", sa.String(200), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_simulation_orders_simulation_id", "simulation_orders", ["simulation_id"])

    _give_started_simulations_their_portfolio(bind)


def _give_started_simulations_their_portfolio(bind) -> None:
    simulations = sa.table(
        "simulations",
        sa.column("id", sa.Integer),
        sa.column("user_id", sa.Integer),
        sa.column("currency", sa.String),
        sa.column("capital", sa.Numeric),
        sa.column("start_date", sa.Date),
        sa.column("portfolio_id", sa.Integer),
    )
    portfolios = sa.table(
        "portfolios",
        sa.column("id", sa.Integer),
        sa.column("user_id", sa.Integer),
        sa.column("name", sa.String),
        sa.column("currency", sa.String),
        sa.column("simulated", sa.Boolean),
        sa.column("created_at", sa.DateTime),
        sa.column("updated_at", sa.DateTime),
    )
    transactions = sa.table(
        "portfolio_transactions",
        sa.column("portfolio_id", sa.Integer),
        sa.column("kind", sa.String),
        sa.column("date", sa.Date),
        sa.column("amount", sa.Numeric),
        sa.column("fees", sa.Numeric),
        sa.column("created_at", sa.DateTime),
    )
    now = datetime.now(timezone.utc)
    rows = bind.execute(
        sa.select(
            simulations.c.id,
            simulations.c.user_id,
            simulations.c.currency,
            simulations.c.capital,
            simulations.c.start_date,
        ).where(simulations.c.portfolio_id.is_(None))
    ).all()
    for sim_id, user_id, currency, capital, start_date in rows:
        portfolio_id = bind.execute(
            portfolios.insert()
            .values(
                user_id=user_id,
                name=f"Simulation {sim_id}",
                currency=currency,
                simulated=True,
                created_at=now,
                updated_at=now,
            )
            .returning(portfolios.c.id)
        ).scalar_one()
        bind.execute(
            transactions.insert().values(
                portfolio_id=portfolio_id,
                kind="deposit",
                date=start_date,
                amount=capital,
                fees=0,
                created_at=now,
            )
        )
        bind.execute(
            simulations.update().where(simulations.c.id == sim_id).values(portfolio_id=portfolio_id)
        )


def downgrade() -> None:
    op.drop_index("ix_simulation_orders_simulation_id", table_name="simulation_orders")
    op.drop_table("simulation_orders")
    order_status.drop(op.get_bind(), checkfirst=True)
    order_side.drop(op.get_bind(), checkfirst=True)
    op.execute("UPDATE simulations SET status = 'active' WHERE status = 'revealing'")
    op.drop_constraint("uq_simulations_portfolio_id", "simulations", type_="unique")
    op.drop_column("simulations", "portfolio_id")
    op.execute(
        "DELETE FROM portfolio_transactions WHERE portfolio_id IN "
        "(SELECT id FROM portfolios WHERE simulated)"
    )
    op.execute("DELETE FROM vigor_thresholds WHERE portfolio_id IN (SELECT id FROM portfolios WHERE simulated)")
    op.execute("DELETE FROM portfolios WHERE simulated")
    op.drop_index("uq_portfolios_user_name", table_name="portfolios")
    op.create_unique_constraint("uq_portfolios_user_name", "portfolios", ["user_id", "name"])
    op.drop_column("portfolios", "simulated")
