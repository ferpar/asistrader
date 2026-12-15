"""Which daily bars are finished, so sync can store only those.

A daily bar fetched while its session is still open carries a provisional
close. Gap-filling sync never revisits a stored day, so a provisional bar
would stay wrong forever. Sync (tickers, FX pairs, benchmarks) therefore
stores only bars of finished sessions (ADR 0005); the price of a session in
progress is only ever a Quote.

The rule: **a bar is finished once its date is before today in UTC.** Yahoo
dates a daily bar by its exchange's local date, and every regular exchange
session closes before midnight UTC of that local date (the Americas close by
~21:00 UTC, Europe and Asia-Pacific earlier; a New Zealand session dated D
ends early on D in UTC). So by the time UTC reaches D+1, the session dated D
is over everywhere. The rule is conservative, not exact: a US bar becomes
storable only at 00:00 UTC rather than at the 16:00 ET close, and an Asian bar
a whole day after its close. It ignores holidays (there is simply no bar to
store) and FX's near-24h trading (Yahoo's FX daily bars are UTC/London days,
which the rule also covers).

`today()` is the single clock every sync path reads; tests stub it.
"""

from datetime import date, datetime, timedelta, timezone

import pandas as pd


def today() -> date:
    """Today's date in UTC: the first day whose bar may still be unfinished."""
    return datetime.now(timezone.utc).date()


def last_finished_day() -> date:
    """The latest date whose daily bar is finished: yesterday, in UTC."""
    return today() - timedelta(days=1)


def drop_unfinished(df: pd.DataFrame, end: date) -> pd.DataFrame:
    """The rows of a yfinance frame dated on or before `end`.

    Yahoo can hand back the live bar even when the requested range stops
    before it, so a fetch trims its result rather than trusting the range.
    """
    if df is None or df.empty:
        return df
    keep = [(idx.date() if hasattr(idx, "date") else idx) <= end for idx in df.index]
    return df[keep]
