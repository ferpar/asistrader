"""FX rate service.

Conversions on top of the market-data port's FX capability, and tracking the
currencies a user needs.

Rates are daily, against USD as the anchor. Conversion between any two
currencies triangulates through USD:

    amount_in_to_ccy = amount × rate_to_usd(from, on_date) / rate_to_usd(to, on_date)

Reads go through the port (`market_data.fx`), which serves stored rates only.
A caller converting many amounts should ask the port for one rate table
covering them all; `get_rate_to_usd` and `convert` here are for a single
day. Rates come to be stored by tracking currencies through the port's
Coverage capability (`ensure_rates_for`); in Yahoo mode that runs
`market_data.yahoo_sync.fx`, which consults yfinance only when it detects a
gap.
"""

from datetime import date, timedelta

from sqlalchemy.orm import Session

from asistrader import market_data

# The lookup rules live on the port; re-exported for this module's callers.
from asistrader.market_data.fx import (  # noqa: F401
    MAX_FALLBACK_DAYS,
    SUBUNIT_CURRENCIES,
    FxRateTable,
    FxRateUnavailable,
)
from asistrader.market_data.fx import normalize_currency as _normalize_currency
from asistrader.services import coverage_service


# ── Reads ──


def get_rate_to_usd(db: Session, currency: str, on_date: date) -> float:
    """Most-recent rate at or before `on_date`, within `MAX_FALLBACK_DAYS`.

    Returns 1.0 for USD. Sub-unit currencies (e.g., 'GBp') are normalized to
    their parent and the rate divided by the parent's sub-unit factor.
    Raises `FxRateUnavailable` if no rate within `MAX_FALLBACK_DAYS` — that's
    a signal the FX sync hasn't been run. (`RateTable` carries rates forward
    without that window, for valuing Holdings day by day.)
    """
    table = market_data.fx(db).rate_table([currency], on_date, on_date)
    return table.rate_to_usd(currency, on_date)


def convert(
    db: Session,
    amount: float,
    from_ccy: str,
    to_ccy: str,
    on_date: date,
) -> float:
    """Convert `amount` from `from_ccy` to `to_ccy` using the rate at `on_date`."""
    if from_ccy == to_ccy:
        return amount
    table = market_data.fx(db).rate_table([from_ccy, to_ccy], on_date, on_date)
    return table.convert(amount, from_ccy, to_ccy, on_date)


class RateTable:
    """Carried rates (no fallback window) for a day-by-day walk up to `end`.

    Each currency's rates are read from the port once, on first use, from
    that first day to `end`; rates should then be asked for on
    non-decreasing days (an earlier day re-reads the currency), and each is
    the latest stored rate on or before that day, however old. Raises
    `FxRateUnavailable` for a day with no earlier rate at all.
    """

    def __init__(self, db: Session, end: date) -> None:
        self._db = db
        self._end = end
        self._tables: dict[str, FxRateTable] = {}

    def rate_to_usd(self, currency: str, day: date) -> float:
        canonical, divisor = _normalize_currency(currency)
        if canonical == "USD":
            return 1.0 / divisor
        table = self._tables.get(canonical)
        if table is None or day < table.start:
            table = market_data.fx(self._db).rate_table([canonical], day, self._end)
            self._tables[canonical] = table
        return table.carried_rate_to_usd(currency, day)

    def factor(self, from_ccy: str, to_ccy: str, day: date) -> float:
        """Units of `to_ccy` per unit of `from_ccy` on `day`."""
        if from_ccy == to_ccy:
            return 1.0
        return self.rate_to_usd(from_ccy, day) / self.rate_to_usd(to_ccy, day)


# ── Tracking ──


def ensure_rates_for(
    db: Session, currencies: list[str], since_date: date
) -> dict:
    """Track every currency's rates back to `since_date` through the
    market-data port's Coverage capability. Returns the outcome per currency
    (`coverage_service.currencies_result`)."""
    return coverage_service.track_currencies(db, currencies, since_date)


# Default lookback when a user has no events / trades on file yet.
DEFAULT_LOOKBACK_DAYS = 365

# Padding applied before the user's earliest event/trade date when fetching FX
# history. Without this, an event on a Saturday would have no rate at or before
# its date in fx_rates (yfinance returns weekday data only, and the fetch starts
# AT the event date). The walk-back in `get_rate_to_usd` would then find nothing
# and `compute_balance` would silently skip that event. 14 days comfortably
# covers any weekend or holiday cluster (longest known: ~5 days).
EARLIEST_DATE_BUFFER_DAYS = 14


def ensure_rates_for_user(db: Session, user_id: int) -> dict:
    """Track FX history covering every currency this user has events, trades or
    Portfolios in.

    Idempotent: tracking data that is already there stores nothing. Intended to be called as a best-effort side
    effect on read endpoints (e.g. /api/fund/events) so users never have to
    manually trigger an initial FX sync.

    The since_date is the earliest date this user has financial data for —
    the min of fund_events.event_date, trades.date_planned and Portfolio
    Transaction dates — minus a
    14-day buffer so the walk-back in get_rate_to_usd always has a weekday
    rate to find (handles weekend/holiday event dates). If no data exists
    yet, falls back to today − DEFAULT_LOOKBACK_DAYS.
    """
    from sqlalchemy import func

    from asistrader.models.db import (
        FundEvent,
        Portfolio,
        PortfolioTransaction,
        Ticker,
        Trade,
        UserFundSettings,
    )

    # User's currencies = distinct ticker currencies on their trades and
    # Portfolio Transactions + their Portfolios' currencies + base.
    ticker_currency_rows = (
        db.query(Ticker.currency)
        .join(Trade, Trade.ticker == Ticker.symbol)
        .filter(Trade.user_id == user_id, Ticker.currency.isnot(None))
        .distinct()
        .all()
    )
    instrument_currency_rows = (
        db.query(Ticker.currency)
        .join(PortfolioTransaction, PortfolioTransaction.ticker == Ticker.symbol)
        .join(Portfolio, Portfolio.id == PortfolioTransaction.portfolio_id)
        .filter(
            Portfolio.user_id == user_id,
            Portfolio.simulated.is_(False),
            Ticker.currency.isnot(None),
        )
        .distinct()
        .all()
    )
    portfolio_currency_rows = (
        db.query(Portfolio.currency)
        .filter(Portfolio.user_id == user_id, Portfolio.simulated.is_(False))
        .distinct()
        .all()
    )
    currencies: set[str] = {
        row[0]
        for row in (
            *ticker_currency_rows,
            *instrument_currency_rows,
            *portfolio_currency_rows,
        )
        if row[0]
    }

    settings = (
        db.query(UserFundSettings)
        .filter(UserFundSettings.user_id == user_id)
        .first()
    )
    base = settings.base_currency if settings and settings.base_currency else "USD"
    currencies.add(base)

    # Oldest date we need rates for, padded backward.
    earliest_event = (
        db.query(func.min(FundEvent.event_date))
        .filter(FundEvent.user_id == user_id)
        .scalar()
    )
    earliest_trade = (
        db.query(func.min(Trade.date_planned))
        .filter(Trade.user_id == user_id)
        .scalar()
    )
    earliest_transaction = (
        db.query(func.min(PortfolioTransaction.date))
        .join(Portfolio, Portfolio.id == PortfolioTransaction.portfolio_id)
        .filter(Portfolio.user_id == user_id, Portfolio.simulated.is_(False))
        .scalar()
    )
    candidates = [
        d
        for d in (earliest_event, earliest_trade, earliest_transaction)
        if d is not None
    ]
    since_date = (
        min(candidates) - timedelta(days=EARLIEST_DATE_BUFFER_DAYS)
        if candidates
        else date.today() - timedelta(days=DEFAULT_LOOKBACK_DAYS)
    )

    return ensure_rates_for(db, sorted(currencies), since_date)
