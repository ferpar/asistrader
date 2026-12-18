# Vigor history is a stored view, computed nightly by AsisTrader

Everything else in AsisTrader is derived on request from its sources (Transactions, bars), but BCR and TTRR need the Vigor of every instrument, Benchmark, Basket Index and Performance Index on every day of up to a year. Rebuilding trend regressions, SMA structure and RSI divergence for each of those days on every page load is a lot of repeated computation. So we store Vigor history as daily snapshots, written by an AsisTrader nightly job (a CLI command run as a scheduled task after Tickbase's Nightly Run). The snapshots are a **stored view, not a source**: bars, Basket members and Transactions stay the source of truth. A new series is backfilled for a year, a series is recomputed when its inputs change (a Basket's members, a Portfolio's Transactions), and a rebuild command regenerates every snapshot from bars. Dividend restatements of adjusted closes do not trigger a recompute, because the drift they cause is small.

Vigor is **absolute**. Each metric is mapped to 0–100 through fixed bounds, calibrated once at the 5th–95th percentile of the tracked universe and frozen as constants. Screening's technical family normalises relative to the set being rated, so there the same instrument scores differently depending on its neighbours. That would make a stored Vigor mean different things in different tables and on different days.

## Considered Options

- **Derive history on request** (like the Performance Index): consistent with the rest of the app, but too much repeated computation per page load.
- **Compute instrument Vigor in Tickbase's Nightly Run**: Baskets and Portfolios exist only in AsisTrader, so their Vigor would still be computed here, leaving two implementations of one formula. It would also stretch Tickbase beyond market data (ADR 0004).
- **Relative normalisation, as in Screening**: rejected for the reason above.
