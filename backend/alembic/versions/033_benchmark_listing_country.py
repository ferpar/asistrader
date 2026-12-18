"""benchmarks keep their Market (listing country)

Benchmarks gain `listing_country`, the ISO-2 country of the listing (their
Market, GLOSSARY.md), copied from their Instrument facts like the tickers'
(028). New Benchmarks store it on creation. Existing ones stay NULL until it
is back-filled from their facts, which needs the market-data source, so it
can't live in a migration: tracking a Benchmark fills it
(`benchmark_service.track_benchmarks`), and so does the one-off
python -m asistrader.cli.backfill_instrument_metadata.

Revision ID: 033
Revises: 032
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "033"
down_revision: Union[str, None] = "032"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("benchmarks", sa.Column("listing_country", sa.String(2), nullable=True))


def downgrade() -> None:
    op.drop_column("benchmarks", "listing_country")
