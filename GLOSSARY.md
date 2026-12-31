# AsisTrader

AsisTrader tracks a trader's operations through their lifecycle and measures instruments, groups of instruments and holdings so the trader can decide where capital should go.

## Holdings

**Portfolio**:
A named collection of the user's long-term Holdings, tracked and measured as one over time. Separate from Trades. A user may have several.
_Avoid_: Account, book

**Transaction**:
A dated financial event within a Portfolio: a Buy or Sell of an instrument, or a Deposit or Withdrawal of money. Transactions are the source of truth: they may be edited, and the Portfolio's whole history is the replay of them as they stand.
_Avoid_: Trade, operation, order

**Deposit**:
A Transaction that moves money into a Portfolio's Cash.
_Avoid_: Inflow, aportación

**Withdrawal**:
A Transaction that moves money out of a Portfolio's Cash.
_Avoid_: Outflow, retirada

**Holding**:
The units of one instrument a Portfolio owns on a given day, as left by its Transactions.
_Avoid_: Position (reserved for Trades), stake

**Portfolio Value**:
The market value of a Portfolio's Holdings on a given day, expressed in the Portfolio's currency. Excludes Cash.
_Avoid_: Saldo, balance, equity

**Cash**:
The money a Portfolio holds outside its Holdings: Deposits and Sell proceeds, less Withdrawals and the cost of Buys.

**Implicit Funding**:
The money a Buy needs beyond the Cash available on its date, treated as deposited that day. Derived from the Transactions, never entered, so a Portfolio works without any Deposits.
_Avoid_: Auto-deposit

**Total Value**:
Portfolio Value plus Cash.
_Avoid_: Equity, net worth

**Invested**:
The total cost of a Portfolio's Holdings on a given day.
_Avoid_: Inversión, capital

**Lot**:
The units bought in one Buy, with their date and cost (fees included). Sells consume the oldest Lots first.
_Avoid_: Tranche, batch

**Closed Lot**:
A Lot, or the part of one, consumed by a Sell, with its proceeds and Realized Gain.

**Split**:
A split event of an instrument (e.g. 2-for-1), as reported by the market data. Not a Transaction: it is applied automatically, multiplying the units of every Lot bought before it without changing their cost. A Trade whose life crosses it is adjusted once, as a broker does: its units multiplied, its entry price and Exit Level prices divided, a fractional unit paid out in cash. The market data reports a spin-off the same way, as a Split whose ratio is not a simple one like 3-for-2 or 1-for-25 (e.g. 1.057), and it is applied as any other.

**Unrealized Gain**:
Portfolio Value minus Invested, in absolute terms or relative to Invested.
_Avoid_: Plusvalía, P&L (when meaning the portfolio-level figure)

**Realized Gain**:
The accumulated result of Sells: proceeds net of fees minus the cost of the Lots they consumed.

**Total Gain**:
Unrealized Gain plus Realized Gain.

**Weighted Days Open**:
The average age of a Portfolio's remaining Lots, each weighted by its cost.
_Avoid_: Días promedio, average aging

**Simple TIR**:
Relative Unrealized Gain annualised linearly over Weighted Days Open. Kept for continuity with the user's spreadsheet; XIRR is the accurate figure.
_Avoid_: TIR anualizada (when meaning XIRR)

**XIRR**:
The annualised return implied by the dates and amounts of Buys, Sells and today's value, for a Portfolio, a Holding or a single Lot. Money-weighted: each amount counts for the time it has been invested.
_Avoid_: TIR (alone)

**Asset Class**:
How a Holding is grouped for reporting: Domestic Stock, International Stock or ETF. Domestic means listed in the user's Home Market. A Holding whose instrument type, or (for a stock) listing country, is unknown is Unclassified until its metadata is backfilled or its Asset Class overridden.
_Avoid_: Category, type (alone)

**Home Market**:
The country a user considers domestic when classifying stocks.

**Performance Index**:
A Portfolio's daily returns with the effect of Buys and Sells removed, chained from 100. It is what gets measured and compared against Baskets and benchmarks.
_Avoid_: Equity curve, NAV

**Payout Simulation**:
A ten-year projection of an amount (a Portfolio's Total Value unless the user sets another) compounding yearly at a constant rate (its XIRR unless the user sets another), with a yearly Cash Out, compared against the same projection without one. A what-if: it never changes the Portfolio.

**Payout Ratio**:
The share of a simulated year's gain taken out as the Cash Out. The rest is reinvested.

**Cash Out**:
The money taken out of a Payout Simulation each year. Either flat, the Payout Ratio of the first year's gain repeated every year, or the Payout Ratio of each year's own gain. A year's value is stated before its Cash Out, which leaves before the next year starts compounding. Never a Transaction.
_Avoid_: Withdrawal (reserved for the Transaction), dividend, payout (for the money; the Payout Ratio is the share)

**Reinvested Gain**:
A simulated year's gain minus its Cash Out: what stays in the Payout Simulation and compounds.
_Avoid_: Marginal income

## Measurement

**Basket**:
A named group of instruments measured as a single unit, to compare against other Baskets when deciding where to rotate capital. Either **Curated** (made by us, visible to all, read-only) or **Personal** (made and seen by one user).
_Avoid_: Family, group, watchlist, theme

**Style**:
The economic behaviour a Basket bets on: Growth, Defensive, Cyclical, Commodities or Financial. Each Style has a driver (what moves it) and sensitivities (what it reacts to). Benchmarks have none.
_Avoid_: Category, type, Interés

**Basket Index**:
The single price series that represents a Basket: its members' daily returns averaged with equal weight, chained from 100.

**Momentum Score**:
A weighted blend of an instrument's 1-month, 3-month, 6-month and 1-year price returns (0.35 / 0.30 / 0.20 / 0.15).

**Clean Momentum**:
The Momentum Score's four windows and weights applied to each window's fitted trend instead of its return, each multiplied by the fit's R², so a steady climb ranks above a sudden jump of the same size.
_Avoid_: Momentum Score (the unweighted measure), quality

**Trend Rate**:
The slope of an instrument's or index's 50-day linear regression, annualised. A measure of price trend, not a return.
_Avoid_: TIR (reserved for Simple TIR and XIRR)

**Vigor**:
An absolute 0–100 score of the technical picture of a price series (an instrument, a Basket Index, a Benchmark or a Performance Index), from its trend rates, SMA structure, RSI divergence, RSI band and short-term change. A given Vigor means the same in every table and on every day.
_Avoid_: Health (reserved for Open Health), technical score

**Yearly Target**:
A return a user expects within a year (30% unless they set another), with its deadline. For a Holding the year runs from its open date and starts again from the close on each anniversary; for anything not held it is the calendar year, from the year's first close.

**Target Pace**:
How many days ahead of or behind its Yearly Target's deadline an instrument, Holding, Basket or Benchmark would reach the target at its recent speed; or that it is receding or has reached it.
_Avoid_: Drift (reserved for Trades)

**Grade**:
A, B or C for a Holding or a Basket member, from whether its return agrees in direction with its Vigor and with its Conviction: A when both agree it is rising, C when both agree it is falling (a candidate to exit), B otherwise (on watch). The return is a Holding's Unrealized Gain, or a Basket member's Momentum Score. Vigor counts as rising or falling only beyond the Vigor Threshold; Conviction above or below 0. Without all three inputs there is no Grade.
_Avoid_: Rating (Conviction is the user's rating), score

**Vigor Threshold**:
The Vigor a Grade compares against: 50, or the average Vigor of a Portfolio's Holdings (or a Basket's members), widened by a margin into a neutral band. Set by each user per Portfolio and per Basket.

**Grade Map**:
The view of a Portfolio's Holdings placed by two chosen measures, by default the Vigor and Unrealized Gain their Grade reads, each sized by its share of the Portfolio Value and marked with its Grade.
_Avoid_: Bubble chart, holdings graph

**BCR (Basket Chronological Reappraisal)**:
The day-by-day ranking of Baskets and Benchmarks by Vigor over time.

**TTRR (Through Time Recorded Ranking)**:
The day-by-day ranking of a Portfolio's Holdings by Vigor over time.

**Radar**:
The view of the technical picture of every tracked instrument and Benchmark (SMA structure, trend regressions, Momentum Score, Clean Momentum, RSI and its divergences), alongside the user's active Trades.

**Radar Preset**:
A user's saved set of Radar filters and sort order.

**Rotation**:
Moving capital from one Basket to another based on how they measure. The app measures and ranks; the user decides and acts.

## Simulation

**Simulation**:
A session placed on a past date in which choices are made on the Radar as it stood then, with nothing later visible, into one Simulated Portfolio. **Blind** (instruments under aliases, prices rebased, the date hidden) or **Named**.
_Avoid_: Backtest (reserved for a Selection Rule's run), replay, game

**Simulation Date**:
The day a Simulation stands on: what is known is what was known at that day's close. It starts on the Simulation's start date and only moves forward.
_Avoid_: As-of date, current date

**Horizon**:
The day a Simulation ends and its result is revealed.

**Reveal**:
The result of a finished Simulation or Backtest: its Simulated Portfolio's return against the Benchmark, the equal-weight universe and the top instruments by Vigor, each bought at the same moments, with the same fee and capital. In a Blind Simulation it also discloses the instruments and the dates.

**Simulated Portfolio**:
The Portfolio a Simulation or Backtest builds, from Transactions dated in the past. Measured like any Portfolio, but kept apart from the user's real Holdings, and with no Implicit Funding: it buys only with the Cash it has.
_Avoid_: Paper portfolio, demo portfolio

**Selection Rule**:
A Radar Preset, how many of its top instruments to hold (equally weighted), and how often to rebalance to them.
_Avoid_: Strategy (reserved for Trades)

**Backtest**:
A Selection Rule applied over a past period, with no human choices. It buys fractions of a unit, as the baselines it is compared with do, so a costly instrument still gets its equal share.
_Avoid_: Simulation (reserved for human choices)

**Player**:
Who makes a Simulation's choices: the user, or one of the user's AI agents, each recorded on its own. A Backtest's Player is its Selection Rule.
_Avoid_: Bot, account

**Order**:
A Player's Buy or Sell in a Simulation, placed on the Simulation Date and filled later as a Transaction of the Simulated Portfolio.
_Avoid_: Calling a Transaction an order

**Rationale**:
A Player's stated reason for a Buy or Sell in a Simulation, shown beside it in the Reveal. Required of agents.

**Training Record**:
The history of a Player's Reveals, showing how often and by how much its choices beat each baseline. A Simulation whose Reveal couldn't be computed is listed, but not counted.

## Instruments

**ISIN**:
The identifier of a security. Shared by all its listings, so it does not pick one on its own.

**TradingView Code**:
The identifier of one listing on TradingView, as `EXCHANGE:SYMBOL` (e.g. `BME:SAN`). A listing identifier, like the Yahoo symbol.
_Avoid_: TradingView ticker, TV symbol

**Market**:
The country of an instrument's listing. A Basket's Market is the set of its members' Markets.
_Avoid_: Mercado, country (alone)

**Exchange**:
The venue of an instrument's listing, as TradingView names it (the prefix of its TradingView Code, e.g. `BME`, `NASDAQ`).
_Avoid_: Market (reserved for the country), bolsa

**Quote**:
An instrument's latest price, possibly taken mid-session, always shown with the time it was taken. Up to about an hour old on a weekday, and stale once more than two hours old on one. What figures about the user's active Trades are measured at, and what a new Trade or Transaction starts from (the Last Close when an instrument has no Quote yet).
_Avoid_: Live price, current price

**Last Close**:
The close of an instrument's latest finished session, always shown with its date. What Radar and Portfolios are measured at. Stale once three weekdays that should have a newer close have none.
_Avoid_: Current price, latest quote

**Conviction**:
A user's own rating of an instrument, from -2 to +2, reached by manual analysis. Each change is dated; the latest counts.
_Avoid_: Manual score, TradingView rating

## Trading

**Open Health**:
Whether an open Trade's price is heading toward its take-profit or its stop-loss.
_Avoid_: Health (alone)

**Split Adjustment**:
The one-time rewrite of a Trade for a Split its life crosses: what it was before and after, and the cash paid for a fractional unit. Shown on the Trade until dismissed, since the broker's orders may need checking.
