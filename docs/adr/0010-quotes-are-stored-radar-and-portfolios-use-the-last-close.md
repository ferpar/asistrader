# Quotes are read from storage, at most an hour old; Radar and Portfolios use the Last Close

Every page load asked for live Quotes for the whole universe (about 277 Symbols) so Radar could overlay them. Tickbase fetched them from Yahoo 30 at a time while the request waited, which took about 28 s in production and timed out more than once (#55–#57). The app is used for swing and position decisions, not intraday execution, so a Quote up to about an hour old is enough. So Tickbase now stores the latest Quote of every tracked Symbol, refreshes them all hourly on weekdays in its worker, and answers `/v1/quotes` only from what it has stored, with each Quote's time (tickbase#31, Tickbase ADR 0003). A Symbol with no stored Quote yet is answered as unpriced, and its first Quote is queued. No page in AsisTrader reaches Yahoo for a price. Quotes are kept for figures about the user's active Trades (live P&L, Open Health, IRR) and for the price a new Trade or Transaction starts from. Radar and Portfolios use the **Last Close**, the close of the latest finished session, shown with its date. Every Quote is shown with the time it was taken, and is flagged stale once more than two hours old on a weekday, which only happens when the refresh is failing. This amends ADR 0004, which said a Quote is never stored.

## Considered Options

- **AsisTrader's worker pulls Quotes hourly into its own table**: quicker to ship, but it copies market data into AsisTrader, which ADR 0004 rules out, and every other app would have to do the same.
- **Keep live Quotes, but only for the Symbols on screen**: smaller requests, but every page still waits on Yahoo, and Radar's sorting needs every Symbol's price at once.
- **The Last Close everywhere**: the cheapest option, but live P&L of an open Trade would lag by up to a day (three days on a Monday).

## Consequences

- AsisTrader's Yahoo mode (local development only) keeps fetching Quotes live, stamped with the time it fetched, so the Quotes port has one shape in both modes.
- An open page re-reads the Quotes of the user's active Trades every 15 minutes while it is visible. Since that only reads what Tickbase has stored, it costs no Yahoo call.
