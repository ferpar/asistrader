"""FX rates in Yahoo mode: the `<CCY>USD=X` gap sync into `fx_rates`.

The table itself is read and written through the Yahoo FX adapter
(`market_data.fx.yahoo`). Mirrors the gap-fill pattern of
`tickers.sync_ticker`.
"""

from datetime import date, timedelta

from sqlalchemy.orm import Session

from asistrader.market_data.fx import normalize_currency
from asistrader.market_data.fx import yahoo as yahoo_fx
from asistrader.market_data.yahoo_sync import finished_bars
from asistrader.market_data.yahoo_sync.history import (
    fetch_from_yfinance,
    get_last_trading_day,
    get_next_trading_day,
)


def _yf_pair_symbol(currency: str) -> str:
    """yfinance symbol for the currency-vs-USD pair (e.g., 'EUR' → 'EURUSD=X')."""
    return f"{currency}USD=X"


def fetch_pair(db: Session, currency: str, start_date: date, end_date: date) -> int:
    """Fetch the `<currency>USD=X` series from yfinance and upsert into fx_rates."""
    df = fetch_from_yfinance(_yf_pair_symbol(currency), start_date, end_date)
    return yahoo_fx.store_pair(db, currency, df)


def sync_fx_pair(db: Session, currency: str, start_date: date) -> dict:
    """Gap-fill mirror of `tickers.sync_ticker` for one currency.

    USD is a no-op (the anchor — rate always 1.0). Sub-unit currencies (e.g.
    'GBp') are normalized to their parent — we sync 'GBP' once and the FX
    port applies the divisor at lookup time. Like tickers, only finished
    daily bars are stored (`finished_bars`): fetches end yesterday in UTC.
    """
    canonical, _ = normalize_currency(currency)
    if canonical == "USD":
        return {"fetched": 0, "skipped": True}

    today = finished_bars.today()
    end = finished_bars.last_finished_day()
    last_trading_day = get_last_trading_day(today)
    earliest, latest = yahoo_fx.stored_bounds(db, canonical)
    fetched = 0

    if earliest is None or latest is None:
        fetched = fetch_pair(db, canonical, start_date, end)
    else:
        first_expected_trading_day = get_next_trading_day(start_date)
        if earliest > first_expected_trading_day:
            backward_end = earliest - timedelta(days=1)
            fetched += fetch_pair(db, canonical, start_date, backward_end)

        if latest < last_trading_day:
            forward_start = latest + timedelta(days=1)
            fetched += fetch_pair(db, canonical, forward_start, end)

    return {"fetched": fetched, "skipped": fetched == 0}


def sync_fx_all(db: Session, currencies: list[str], start_date: date) -> dict:
    """Run `sync_fx_pair` per currency. Mirrors `tickers.sync_all`."""
    results: dict[str, int] = {}
    errors: dict[str, str] = {}
    skipped: list[str] = []
    total_rows = 0

    for currency in currencies:
        if currency == "USD":
            skipped.append(currency)
            continue
        try:
            result = sync_fx_pair(db, currency, start_date)
            results[currency] = result["fetched"]
            total_rows += result["fetched"]
            if result["skipped"]:
                skipped.append(currency)
        except Exception as exc:
            errors[currency] = str(exc)
            results[currency] = 0

    return {
        "results": results,
        "total_rows": total_rows,
        "skipped": skipped,
        "errors": errors,
    }
