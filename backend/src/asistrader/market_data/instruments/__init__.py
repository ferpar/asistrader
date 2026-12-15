"""Instruments: symbol search and instrument facts (name, currency, type,
listing country, price hint), live for any Symbol, tracked or not.

AsisTrader keeps its own copy of the facts in the `tickers` table (ADR 0004);
this capability is where that copy is filled from.

The port (value types and interface) lives in `port`; it is re-exported
here, so callers import from `asistrader.market_data.instruments`.

Adapters:
  * `yahoo.YahooInstruments` — Yahoo's search endpoint and yfinance `.info`.
  * `service.ServiceInstruments` — the market-data service (Tickbase).
  * `fake.FakeInstruments`   — in-memory, for tests.

Every adapter must pass `tests/test_market_data/test_instruments_contract.py`.
"""

from asistrader.market_data.instruments.port import (
    ETF,
    INDEX,
    STOCK,
    InstrumentFacts,
    InstrumentMatch,
    Instruments,
    InstrumentsUnavailableError,
)

__all__ = [
    "ETF",
    "INDEX",
    "STOCK",
    "InstrumentFacts",
    "InstrumentMatch",
    "Instruments",
    "InstrumentsUnavailableError",
]
