"""Coverage: which market data exists, and keeping it fresh (`track`).

Bars, Splits and FX serve stored data only. Tracking is how it comes to be
stored: every place that needs an instrument's or a currency's data from a
date onwards tracks it (the login and page-load syncs, the Sync button,
adding a Basket member, Portfolio Buys, FX fills during a read).

While capabilities are mixed, Coverage must follow Bars (ADR 0005): both
are configured with the same adapter, so an instrument is tracked wherever
its data is read from. The app refuses to start otherwise
(`config.MarketDataConfig.check`).

The port (value types and interface) lives in `port`; it is re-exported
here, so callers import from `asistrader.market_data.coverage`.

Adapters:
  * `yahoo.YahooCoverage` — today's request-driven yfinance gap sync into
    AsisTrader's own tables, with metadata backfill, history repair and FX.
  * `service.ServiceCoverage` — tracking on the market-data service
    (Tickbase), with a per-process tracked set so syncs stay cheap.
  * `fake.FakeCoverage`   — an in-memory market, for tests.

Every adapter must pass `tests/test_market_data/test_coverage_contract.py`.
"""

from asistrader.market_data.coverage.port import Coverage, CoverageReport, TrackStatus

__all__ = ["Coverage", "CoverageReport", "TrackStatus"]
