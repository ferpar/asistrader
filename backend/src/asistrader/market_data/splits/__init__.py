"""Splits: the split events of any number of Symbols.

The port (value types and interface) lives in `port`; it is re-exported
here, so callers import from `asistrader.market_data.splits`.

Adapters:
  * `yahoo.YahooSplits` — AsisTrader's `ticker_splits` table, filled by the
    request-driven yfinance sync.
  * `service.ServiceSplits` — the market-data service (Tickbase).
  * `fake.FakeSplits`   — in-memory, for tests.

Splits must follow Bars (ADR 0005): a Portfolio applies Splits to raw
closes, so both come from the same data set. The app refuses to start
otherwise (`config.MarketDataConfig.check`).

Every adapter must pass `tests/test_market_data/test_splits_contract.py`.
"""

from asistrader.market_data.splits.port import Split, Splits, SplitsUnavailableError

__all__ = ["Split", "Splits", "SplitsUnavailableError"]
