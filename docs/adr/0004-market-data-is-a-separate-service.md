---
status: accepted
---

# Market data is a separate service with its own database

AsisTrader used to pull prices, Splits, FX rates and instrument facts from Yahoo itself, inside user requests (on login, on page loads, and when adding an instrument), so data was only as fresh as the last visit. We are keeping legacy AsisTrader running while building new apps on the same data (starting with a dedicated Portfolio app), so we moved market data into its own service. It has its own database and refreshes on a nightly schedule. Apps reach its data only through its API. The service owns market facts only: Daily Bars (raw and adjusted closes, finished sessions only), Splits and dividends, FX rates, instrument facts, symbol search, and Quotes. What an instrument *means* to an app (a user's benchmarks, Baskets, asset-class overrides, cached computations) stays in that app, so a benchmark is just an index instrument to the service. Apps tell the service which instruments to cover by tracking them. Tracking an unknown instrument loads its history before returning, so users still see it straight away.

## Considered Options

- **A worker process inside AsisTrader, sharing its database**: the cheapest option and enough to take Yahoo out of the request path, but every new app would have to read AsisTrader's tables.
- **Separate service, apps read its tables directly (read-only)**: a cheaper migration, but the table layout becomes a contract with every app, which defeats the separation.
- **Each app keeps a local copy pulled from the service**: avoids network reads, but adds a sync problem per app.

## Consequences

- The service lives in its own repository and deploys as its own Coolify resource. Coolify cannot build one resource from another repository, so a single combined deploy was never an option. AsisTrader reaches it over HTTPS at a public domain given by configuration, through Coolify's proxy, and every request carries the App's key; only a health check answers without one. A private route over Coolify's shared Docker network was tried first and dropped: container names there change on every deploy, every attached stack shares one DNS space (AsisTrader's `db` would be visible to the others), and apps hosted elsewhere couldn't reach it anyway.

- AsisTrader's direct SQL reads of prices and FX (SL/TP detection, Portfolio valuation, Basket Index, IRR, FX conversion) go through a client, so the service needs bulk endpoints such as "closes for N symbols since a date" and "FX rate table for a range" rather than per-price calls.
- AsisTrader's `tickers` table splits: market facts move to the service, and app-specific attributes stay.
- One deliberate exception to reading through the API: AsisTrader keeps a copy of instrument facts (name, currency, type, listing country, price hint) in its own `tickers` table, refreshed from the service whenever it tracks or reads an instrument. Currency is read throughout the money calculations, and the table must exist anyway as the foreign-key target. Bars, Splits and FX rates are never copied.
- Only tracking reaches Yahoo for stored data. A read of an untracked instrument (bars, Splits, FX) reports it as untracked instead of fetching, so reads stay fast and a mistyped symbol never triggers a download. Quotes and search are the exception: they are live for any symbol.
- An instrument's Symbol is its identity across the service and every app. A symbol rename (e.g. FB → META) is handled as a rare manual operation rather than by introducing internal ids that every app would have to translate.
- Today's price exists only as a Quote, never as a stored bar. This also removes the old risk of storing an unfinished intraday bar that nothing ever corrected.

## Amendment (2026-12, ADR 0010): Quotes are stored

Quotes are no longer live for any symbol: Tickbase stores each tracked Symbol's latest Quote, refreshes them hourly on weekdays, and serves only what it stored. Today's price is still never a stored bar.
