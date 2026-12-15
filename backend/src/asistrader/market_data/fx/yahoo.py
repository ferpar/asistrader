"""Yahoo FX adapter: AsisTrader's own `fx_rates` table.

The table is filled by tracking currencies in Yahoo mode (the Yahoo
Coverage adapter runs `market_data.yahoo_sync.fx.sync_fx_pair`), which stores
finished daily bars of each `<CCY>USD=X` pair. This module is the only place
that reads or writes the table: `YahooFx` serves the port's reads, and the
functions below are the table access of Yahoo mode's sync and unfinished-bar
repair (`market_data.yahoo_sync`).
"""

from collections import defaultdict
from collections.abc import Sequence
from datetime import date

import pandas as pd
from sqlalchemy import and_, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from asistrader.market_data.fx.port import Fx, FxRate, FxRateTable, pairs_for
from asistrader.models.db import FxRate as FxRateRow


class YahooFx(Fx):
    """FX rates read from the `fx_rates` table. Bound to the caller's session."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def rate_table(
        self, currencies: Sequence[str], start: date, end: date
    ) -> FxRateTable:
        wanted = pairs_for(currencies)
        if not wanted:
            return FxRateTable(start=start, end=end)

        columns = (FxRateRow.currency, FxRateRow.date, FxRateRow.rate_to_usd)
        within = (
            self._db.query(*columns)
            .filter(
                FxRateRow.currency.in_(wanted),
                FxRateRow.date >= start,
                FxRateRow.date <= end,
            )
            .all()
        )
        # Each currency's latest rate before the range, however old, so the
        # range's first days can be looked up.
        latest_before = (
            select(FxRateRow.currency, func.max(FxRateRow.date).label("date"))
            .where(FxRateRow.currency.in_(wanted), FxRateRow.date < start)
            .group_by(FxRateRow.currency)
            .subquery()
        )
        before = (
            self._db.query(*columns)
            .join(
                latest_before,
                and_(
                    FxRateRow.currency == latest_before.c.currency,
                    FxRateRow.date == latest_before.c.date,
                ),
            )
            .all()
        )

        stored: dict[str, list[FxRate]] = defaultdict(list)
        for currency, day, rate in (*before, *within):
            stored[currency].append(FxRate(currency, day, rate))
        return FxRateTable.select(start, end, stored)


# ── Sync's table access (Yahoo mode only) ──


def stored_bounds(db: Session, currency: str) -> tuple[date | None, date | None]:
    """Earliest and latest stored dates for a currency."""
    result = (
        db.query(func.min(FxRateRow.date), func.max(FxRateRow.date))
        .filter(FxRateRow.currency == currency)
        .first()
    )
    if result:
        return result[0], result[1]
    return None, None


def store_pair(db: Session, currency: str, df: pd.DataFrame) -> int:
    """Upsert a yfinance OHLCV frame as `(currency, date, rate_to_usd=close)` rows."""
    if df.empty:
        return 0

    rows = []
    for idx, row in df.iterrows():
        rate_date = idx.date() if hasattr(idx, "date") else idx
        close = row.get("Close")
        if close is None or pd.isna(close):
            continue
        rows.append(
            {
                "currency": currency,
                "date": rate_date,
                "rate_to_usd": float(close),
            }
        )
    if not rows:
        return 0

    stmt = pg_insert(FxRateRow).values(rows)
    stmt = stmt.on_conflict_do_update(
        constraint="uq_fx_rates_currency_date",
        set_={"rate_to_usd": stmt.excluded.rate_to_usd},
    )
    db.execute(stmt)
    db.commit()
    return len(rows)


def delete_after(db: Session, end: date) -> int:
    """Delete every stored rate dated after `end` (uncommitted). Returns rows deleted."""
    return db.query(FxRateRow).filter(FxRateRow.date > end).delete(synchronize_session=False)


def first_dates(db: Session) -> dict[str, date]:
    """The first stored day of every currency with rates."""
    rows = db.execute(
        select(FxRateRow.currency, func.min(FxRateRow.date)).group_by(FxRateRow.currency)
    ).all()
    return {currency: first for currency, first in rows}


def stored_since(db: Session, start: date) -> dict[str, date]:
    """Earliest stored day of every currency with a rate on or after `start`."""
    rows = db.execute(
        select(FxRateRow.currency, func.min(FxRateRow.date), func.max(FxRateRow.date))
        .group_by(FxRateRow.currency)
        .order_by(FxRateRow.currency)
    ).all()
    return {currency: earliest for currency, earliest, latest in rows if latest >= start}
