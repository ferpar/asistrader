"""Quotes: the latest price of a Symbol, with the time it was taken.

A Quote is never stored as a bar (ADR 0004). Tickbase stores the latest Quote
of every tracked Symbol and refreshes it hourly on weekdays, so a Quote can be
up to about an hour old (ADR 0010); every Quote says when it was taken.

The port (value types and interface) lives in `port`; it is re-exported
here, so callers import from `asistrader.market_data.quotes`.

Adapters:
  * `yahoo.YahooQuotes` — yfinance, live, stamped with the fetch time, with a
    60 s process-local cache (local development).
  * `service.ServiceQuotes` — the market-data service (Tickbase): its stored
    Quotes, with Tickbase's time.
  * `fake.FakeQuotes`   — in-memory, for tests.

Every adapter must pass `tests/test_market_data/test_quotes_contract.py`.
"""

from asistrader.market_data.quotes.port import Quote, QuoteBatch, Quotes

__all__ = ["Quote", "QuoteBatch", "Quotes"]
