# A Portfolio has Cash, funded implicitly when Deposits fall short

To show where Sell proceeds go (and later dividends, #68), a Portfolio gains Deposit and Withdrawal Transactions and a Cash balance. We did not want to require a Deposit before the first Buy: a new Portfolio would gain friction, and every existing Portfolio would need back-filled Deposits. So when a Buy needs more Cash than is available on its date, replay treats the shortfall as **Implicit Funding** on that date. Implicit Funding is derived from the Transactions and never stored, so editing a Buy or adding a real Deposit reshapes it automatically. A Withdrawal beyond the available Cash is rejected, as an oversell is.

Portfolio Value still **excludes** Cash, and the Performance Index still measures the Holdings only. The Index is compared with Baskets and Benchmarks, which never hold cash, so idle Cash after a Sell would drag the Portfolio down unfairly. The money-in-the-Portfolio figure is the new Total Value (Portfolio Value plus Cash). Each Portfolio's Cash is its own and is never linked to the trading fund (ADR 0001).

## Considered Options

- **Require explicit Deposits** (a Buy without Cash is rejected): accurate, but adds friction at creation and breaks existing Portfolios.
- **Store automatic Deposits as flagged rows**: they would go stale whenever the Buy behind them is edited.
- **Count Cash in Portfolio Value and the Performance Index**: measures the whole Portfolio, but distorts the comparison with Baskets and changes the meaning of existing figures.
