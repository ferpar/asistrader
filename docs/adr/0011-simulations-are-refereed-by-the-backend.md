# Simulations are refereed by the backend, which also computes the Radar's cards

A Simulation places a Player (the user, or one of the user's AI agents through MCP) on a past date and must show nothing after it: in a Blind Simulation not even the instruments' names, their price levels or the date. An agent knows market history far better than any user, so a leak is worth more to it, and it calls the API directly rather than through a screen. So the backend referees: it owns the Simulation's clock, serves only series cut off at the Simulation Date (aliased and rebased when Blind), fills the orders and computes the Reveal. An agent's API key is scoped to the Simulation's tools and cannot reach bars, quotes, Portfolios or Trades, any of which would leak the future.

Refereeing is about the data, so computing the Radar's cards from series already cut off could run anywhere, a local MCP server on the agent's hardware included. We compute them in the backend anyway, in Python, because:

- **Backtests run with no client.** A Selection Rule applies a Radar Preset's filters and sort on every rebalance date, on the worker. That needs the cards and the Preset logic server-side whatever the MCP does.
- **Most of the math is already there.** Vigor's port of the Radar's indicators (ADR 0006) covers SMAs, trend regressions, RSI, pivots and divergences. What's left is the rest of a card (structure code, R², divergence lines, Momentum Score) and the Preset filters and sorts that don't concern Trades.
- **A remote MCP needs no install.** Served by the backend at `/mcp`, it works from any MCP client, including web, mobile and cloud agents.

The web UI's simulated Radar draws the server's cards with the existing card components. It doesn't recompute them.

This supersedes `docs/mcp-plan.md`'s Node MCP server over a shared TypeScript package for the Simulation's tools, and its rejection of porting derivations to Python, made when the Radar's indicators had no Python twin.

Choices are orders, not instant fills. A Buy or Sell placed on the Simulation Date is filled at the next session's open, and only when the clock moves past that day, so placing an order never reveals a later price. An order that can't fill then (its instrument didn't trade, no FX rate, no Cash) is closed unfilled rather than left to fill later against another day's Cash. A Blind Simulation trades fractional units, and shows them on the rebased basis, so neither its units nor the Cash it has left give away a price level. A Backtest trades fractional units too: it has no human Player for whom whole units would be realistic, and it is compared with baselines bought in fractional units, so at a large N a costly instrument would otherwise go unbought and its share sit in Cash. Its Sells still close whole positions.

## Considered Options

- **Local Node MCP over the shared TypeScript package** (`docs/mcp-plan.md`), computing cards from cut-off series the backend serves. One implementation of the indicators for interactive play, but Backtests would still need the Python port, or run in a client. Every agent's machine needs Node and a checkout, and the package extraction (never committed) rewrites the imports of about 80 frontend files.
- **Serve cut-off series and let every client compute.** Like the above, minus the shared package: every client reimplements the cards.

## Consequences

- Two implementations of the Radar's cards and Preset filters and sorts (TypeScript for the live Radar, Python for Simulations and Backtests), held together by a parity fixture. A change to one that the fixture doesn't cover can drift.
- A past date's Radar is static, so it is computed by the worker (ADR 0008) when a Simulation reaches that date, stored per date, and shared by every Simulation on it. Reads never compute: a Radar not stored yet is `pending`. The Reveal is computed by its own job. These jobs run on a `simulation` queue with a worker of its own, so a Player's step never waits behind the hourly Vigor refresh (ADR 0008's worker runs one job at a time). That costs one more container with the backend's memory footprint.
- The backend gains API keys (named, hashed, shown once, revocable, scoped) and an MCP endpoint.
- The pure computation over market data (past-date Radar cards, Preset filters and sorts, Backtests, baseline indexes) is an engine module that reads only the market-data ports (Bars, FX, Splits) and takes Presets and Selection Rules as plain data, never AsisTrader's models. An architecture test enforces this, so the engine can later become a separate backtesting service, the way Tickbase did (ADR 0004). Simulations, Players, Simulated Portfolios, the Training Record, API keys and MCP stay in AsisTrader.
