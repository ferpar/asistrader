"""Bars: stored daily bars of any number of Symbols, with raw and adjusted
closes (ADR 0002) and each Symbol's stored date bounds.

A benchmark's series is just an index Instrument's bars.

The port (value types and interface) lives in `port`; it is re-exported
here, so callers import from `asistrader.market_data.bars`.

Adapters:
  * `yahoo.YahooBars` — AsisTrader's own tables, filled by the request-driven
    yfinance sync.
  * `service.ServiceBars` — the market-data service (Tickbase).
  * `fake.FakeBars`   — in-memory, for tests.

Every adapter must pass `tests/test_market_data/test_bars_contract.py`.
"""

from asistrader.market_data.bars.port import (
    Bar,
    Bars,
    BarsUnavailableError,
    CloseSeries,
    DateBounds,
)

__all__ = ["Bar", "Bars", "BarsUnavailableError", "CloseSeries", "DateBounds"]
