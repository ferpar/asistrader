"""Tracking market data through the port's Coverage capability (`track`).

Every sync AsisTrader triggers goes through `track`: the login and page-load
syncs, the Sync button, adding a Basket member, Portfolio Buys and FX fills
during a read. The functions here track and summarise the report in the shape
the sync endpoints have always answered with:
`{"results", "total_rows", "skipped", "errors"}`.
"""

from collections.abc import Mapping, Sequence
from datetime import date

from sqlalchemy.orm import Session

from asistrader import market_data
from asistrader.market_data.coverage import CoverageReport, TrackStatus


def _summarise(entries: Mapping[str, TrackStatus], skip_anchor: bool = False) -> dict:
    results: dict[str, int] = {}
    errors: dict[str, str] = {}
    skipped: list[str] = []
    for key, status in entries.items():
        if skip_anchor and key == "USD":
            # The anchor: never fetched, so skipped and not a result.
            skipped.append(key)
        elif status.error is not None:
            errors[key] = status.error
            results[key] = 0
        else:
            results[key] = status.stored
            if status.stored == 0:
                skipped.append(key)
    return {
        "results": results,
        "total_rows": sum(results.values()),
        "skipped": skipped,
        "errors": errors,
    }


def symbols_result(report: CoverageReport, symbols: Sequence[str]) -> dict:
    """The tracked Symbols' outcome, keyed by `symbols` as the caller spelled
    them: rows stored per Symbol, their total, the Symbols that needed
    nothing and the ones that failed."""
    return _summarise({s: report.symbols[s.upper()] for s in symbols})


def currencies_result(report: CoverageReport) -> dict:
    """The tracked currencies' outcome, like `symbols_result`. USD, the
    anchor, is only ever skipped."""
    return _summarise(report.currencies, skip_anchor=True)


def track_symbols(db: Session, symbols: Sequence[str], since: date) -> dict:
    """Track `symbols` (and so their currencies) from `since`.

    Returns the Symbols' outcome (`symbols_result`) with their currencies'
    under "fx".
    """
    report = market_data.coverage(db).track(symbols, [], since)
    return {**symbols_result(report, symbols), "fx": currencies_result(report)}


def track_currencies(db: Session, currencies: Sequence[str], since: date) -> dict:
    """Track `currencies`' FX rates from `since`. Returns their outcome
    (`currencies_result`)."""
    return currencies_result(market_data.coverage(db).track([], currencies, since))
