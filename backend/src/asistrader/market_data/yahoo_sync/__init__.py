"""Yahoo mode's sync, restatement and maintenance (the Yahoo adapter, ADR 0005).

The Yahoo adapter is AsisTrader's own market-data tables plus the
request-driven yfinance sync that fills them. Each capability's `yahoo.py`
reads its tables; this package is the sync side, shared by the capabilities:

  * `history`       — yfinance history fetches (single, bulk, splits) and the
                      weekday trading calendar gap detection uses;
  * `finished_bars` — the clock and the "finished bars only" rule;
  * `tickers`       — an instrument's bars and Splits (`market_data`,
                      `ticker_splits`): gap sync with restatement on a new
                      split or dividend (ADR 0002), history repair, and the
                      maintenance operations (fetch, extend, force-refresh,
                      adjusted-close and Split backfills);
  * `benchmarks`    — an index Instrument's bars (`benchmark_market_data`);
  * `fx`            — `<CCY>USD=X` rates (`fx_rates`, through `fx.yahoo`);
  * `unfinished_bars` — the one-off repair of bars stored mid-session.

Who calls it: tracking goes through the port (`market_data.coverage(db)`),
whose Yahoo adapter (`coverage.yahoo.YahooCoverage`) runs the gap syncs here.
Yahoo-only maintenance (the market-data endpoints' fetch, extend and
force-refresh, and the CLIs under `asistrader.cli`) calls this package
explicitly. Nothing else may: `tests/test_architecture.py` enforces it.
"""
