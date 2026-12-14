"""The market-data port (ADR 0005).

AsisTrader reads market data through this package, never from a source
directly. The port is shaped around what AsisTrader reads and split into
capabilities: Bars, Splits, FX, Instruments, Quotes and Coverage. Each
capability is a subpackage holding its plain value types, its interface and
its adapters; `config` and `wiring` pick each capability's adapter at startup.

Capabilities behind the port so far: Quotes, Instruments, FX, Bars, Splits,
Coverage.

From a service:

    from asistrader import market_data
    batch = market_data.quotes(db).get_quotes(symbols)
    table = market_data.fx(db).rate_table(currencies, start, end)
    report = market_data.coverage(db).track(symbols, currencies, since)

From a route, as a FastAPI dependency:

    def endpoint(quotes: Quotes = Depends(market_data.get_quotes)): ...
"""

from fastapi import Depends
from sqlalchemy.orm import Session

from asistrader.db.database import get_db
from asistrader.market_data import wiring
from asistrader.market_data.bars import Bar, Bars, CloseSeries, DateBounds
from asistrader.market_data.coverage import Coverage, CoverageReport, TrackStatus
from asistrader.market_data.fx import Fx, FxRate, FxRateTable, FxRateUnavailable
from asistrader.market_data.instruments import Instruments
from asistrader.market_data.quotes import Quote, QuoteBatch, Quotes
from asistrader.market_data.splits import Split, Splits

__all__ = [
    "Quote",
    "QuoteBatch",
    "Quotes",
    "get_quotes",
    "quotes",
    "Instruments",
    "get_instruments",
    "instruments",
    "Fx",
    "FxRate",
    "FxRateTable",
    "FxRateUnavailable",
    "fx",
    "get_fx",
    "Bar",
    "Bars",
    "CloseSeries",
    "DateBounds",
    "bars",
    "get_bars",
    "Split",
    "Splits",
    "splits",
    "get_splits",
    "Coverage",
    "CoverageReport",
    "TrackStatus",
    "coverage",
    "get_coverage",
]


def quotes(db: Session | None = None) -> Quotes:
    """The configured Quotes adapter, bound to `db`.

    Pass the session you're working in: an adapter may release its
    connection before going to the network.
    """
    return wiring.current().quotes(db)


def get_quotes(db: Session = Depends(get_db)) -> Quotes:
    """FastAPI dependency for the configured Quotes adapter, bound to the
    request's session."""
    return quotes(db)


def instruments(db: Session | None = None) -> Instruments:
    """The configured Instruments adapter, bound to `db`."""
    return wiring.current().instruments(db)


def get_instruments(db: Session = Depends(get_db)) -> Instruments:
    """FastAPI dependency for the configured Instruments adapter, bound to the
    request's session."""
    return instruments(db)


def fx(db: Session) -> Fx:
    """The configured FX adapter, bound to `db`."""
    return wiring.current().fx(db)


def get_fx(db: Session = Depends(get_db)) -> Fx:
    """FastAPI dependency for the configured FX adapter, bound to the
    request's session."""
    return fx(db)


def bars(db: Session) -> Bars:
    """The configured Bars adapter, bound to `db`."""
    return wiring.current().bars(db)


def get_bars(db: Session = Depends(get_db)) -> Bars:
    """FastAPI dependency for the configured Bars adapter, bound to the
    request's session."""
    return bars(db)


def splits(db: Session) -> Splits:
    """The configured Splits adapter, bound to `db`."""
    return wiring.current().splits(db)


def get_splits(db: Session = Depends(get_db)) -> Splits:
    """FastAPI dependency for the configured Splits adapter, bound to the
    request's session."""
    return splits(db)


def coverage(db: Session) -> Coverage:
    """The configured Coverage adapter, bound to `db`."""
    return wiring.current().coverage(db)


def get_coverage(db: Session = Depends(get_db)) -> Coverage:
    """FastAPI dependency for the configured Coverage adapter, bound to the
    request's session."""
    return coverage(db)
