---
status: accepted
---

# AsisTrader reads market data through a port with two permanent adapters

AsisTrader reads market data through a port shaped around what it needs, not around what Yahoo offers. The port covers Bars, Splits, FX, Instruments, Quotes and Coverage (`track`). It has two adapters that we keep permanently. The **Yahoo adapter** is AsisTrader's own tables plus today's request-driven yfinance sync. The **service adapter** is a client for the market-data service (ADR 0004). We keep both so AsisTrader can still run without the service: for standalone or self-hosted use, and as a manual fallback while the service has trouble. The adapter is chosen per capability by configuration at deploy time, never by automatic failover at runtime. Each mode reads a different data set, and the two could disagree after restatements.

## Consequences

- This amends ADR 0004's migration. AsisTrader's market-data tables are never dropped. In service mode nothing writes to them, and switching back to Yahoo mode runs a one-off catch-up sync, which restates history through the existing new-Split and dividend detection (ADR 0002).
- While capabilities are mixed, Coverage must follow Bars, so an instrument is tracked wherever its data is read from. Splits must follow Bars too: a Portfolio applies Splits to raw closes, and Splits from the other data set may be stale or disagree with them after a restatement.
- A contract test suite runs against every adapter (fake, Yahoo, service). It is the main guard against the two modes drifting apart.
- Login sync, page-load sync and adding an instrument all go through `track`. With the Yahoo adapter that is today's gap sync; with the service adapter it is a cheap coverage request that skips instruments already known to be tracked. The frontend is the same in both modes.
- Yahoo mode keeps its request-driven freshness; AsisTrader gets no scheduler. It does adopt the service's "finished bars only" rule, so an unfinished intraday bar is never stored.
- The Yahoo adapter and the service keep **separate copies** of the sync and restatement code, rather than sharing a library. The service is new and will change often, and a shared library would force both into lockstep releases. Fixes are carried across by hand. Revisit a shared `market-data-core` package once the service's sync logic settles.
