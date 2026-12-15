"""Quotes: the latest price of any Symbol, live.

Unlike stored data (Bars, Splits, FX), a Quote is available for any symbol,
tracked or not, and is never stored as a bar (ADR 0004).

The port (value types and interface) lives in `port`; it is re-exported
here, so callers import from `asistrader.market_data.quotes`.

Adapters:
  * `yahoo.YahooQuotes` — yfinance, with a 60 s process-local cache.
  * `service.ServiceQuotes` — the market-data service (Tickbase).
  * `fake.FakeQuotes`   — in-memory, for tests.

Every adapter must pass `tests/test_market_data/test_quotes_contract.py`.
"""

from asistrader.market_data.quotes.port import Quote, QuoteBatch, Quotes

__all__ = ["Quote", "QuoteBatch", "Quotes"]
