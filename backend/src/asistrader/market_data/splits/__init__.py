"""Splits: the split events of any number of Symbols.

The port (value types and interface) lives in `port`; it is re-exported
here, so callers import from `asistrader.market_data.splits`.

Adapters:
  * `yahoo.YahooSplits` — AsisTrader's `ticker_splits` table, filled by the
    request-driven yfinance sync.
  * `fake.FakeSplits`   — in-memory, for tests.

Every adapter must pass `tests/test_market_data/test_splits_contract.py`.
"""

from asistrader.market_data.splits.port import Split, Splits

__all__ = ["Split", "Splits"]
