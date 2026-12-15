"""yfinance history fetches, finished bars only, and the weekday trading
calendar the gap syncs use."""

from datetime import date, timedelta

import pandas as pd
import yfinance as yf

from asistrader.market_data.yahoo_sync import finished_bars

# ── Force-refresh bulk path ──
#
# Force-refresh re-fetches every ticker's full history. With ~130 tickers a
# serial loop would fire 130 sequential yfinance calls and Yahoo throttles
# around ~50 in quick succession. Instead we batch via `yf.download(tickers=...)`
# which fetches a chunk concurrently in one call, then pause briefly before
# the next chunk so we stay well below the rate limit.
BULK_HISTORY_CHUNK_SIZE = 20
BULK_HISTORY_CHUNK_DELAY_SECONDS = 2.0
# A chunk covers BULK_HISTORY_CHUNK_SIZE symbols of full history, so allow more
# headroom than a spot-price fetch — but still bound it.
BULK_HISTORY_TIMEOUT_SECONDS = 60


def get_last_trading_day(reference_date: date) -> date:
    """Get the expected last trading day based on the day of week.

    Accounts for weekends but not holidays.

    Args:
        reference_date: The reference date

    Returns:
        The expected last trading day
    """
    weekday = reference_date.weekday()
    if weekday == 0:  # Monday
        return reference_date - timedelta(days=3)  # Friday
    elif weekday == 6:  # Sunday
        return reference_date - timedelta(days=2)  # Friday
    else:  # Tuesday-Saturday
        return reference_date - timedelta(days=1)  # Previous day


def get_next_trading_day(reference_date: date) -> date:
    """Get the expected next trading day based on the day of week.

    Accounts for weekends but not holidays.

    Args:
        reference_date: The reference date

    Returns:
        The expected next trading day
    """
    weekday = reference_date.weekday()
    if weekday == 4:  # Friday
        return reference_date + timedelta(days=3)  # Monday
    elif weekday == 5:  # Saturday
        return reference_date + timedelta(days=2)  # Monday
    else:  # Sunday-Thursday
        return reference_date + timedelta(days=1)  # Next day


def fetch_from_yfinance(symbol: str, start_date: date, end_date: date) -> pd.DataFrame:
    """Fetch OHLCV data from yfinance, finished bars only.

    Args:
        symbol: Ticker symbol (e.g., 'ASML')
        start_date: Start date for data range
        end_date: End date for data range (inclusive). Capped at the last
            finished day (`finished_bars`), so an unfinished intraday bar is
            never returned; a range that starts after the cap returns an
            empty frame without asking Yahoo.

    Returns:
        DataFrame with columns: Open, High, Low, Close, Adj Close, Volume,
        Dividends, Stock Splits. Index is DatetimeIndex

    Note:
        We pass `auto_adjust=False` so the OHLC values are not back-adjusted
        for dividends. yfinance's default (`True`) does that, which silently
        lowers historical lows below the user's entry/SL levels and causes
        false-positive auto-detect hits. Yahoo still adjusts these prices for
        splits (ADR 0002); split events come in "Stock Splits" and are stored
        by `tickers.store_market_data` so Portfolios can apply them. Yahoo
        restates earlier bars on every new split or dividend, so the sync
        re-fetches the stored range when one arrives (see
        `tickers._fetch_and_store_forward`).
    """
    end_date = min(end_date, finished_bars.last_finished_day())
    if start_date > end_date:
        return pd.DataFrame()
    ticker = yf.Ticker(symbol)
    # yfinance end is exclusive, so add 1 day
    end_date_exclusive = end_date + pd.Timedelta(days=1)
    df = ticker.history(
        start=start_date,
        end=end_date_exclusive,
        auto_adjust=False,
    )
    return finished_bars.drop_unfinished(df, end_date)


def fetch_splits_from_yfinance(symbol: str) -> pd.Series:
    """Every split event Yahoo knows for the symbol: ratio indexed by date."""
    return yf.Ticker(symbol).splits


def fetch_bulk_from_yfinance(
    symbols: list[str],
    start_date: date,
    end_date: date,
) -> dict[str, pd.DataFrame]:
    """Fetch OHLCV history for multiple symbols in a single yfinance call.

    Returns a dict `{symbol → per-symbol DataFrame}`. Symbols missing from
    yfinance's response (delisted, typos) are simply absent from the result.
    Like `fetch_from_yfinance`, `end_date` is capped at the last finished
    day, so only finished bars come back.
    """
    end_date = min(end_date, finished_bars.last_finished_day())
    if not symbols or start_date > end_date:
        return {}

    end_exclusive = end_date + pd.Timedelta(days=1)
    df = yf.download(
        tickers=symbols,
        start=start_date,
        end=end_exclusive,
        auto_adjust=False,
        actions=True,
        progress=False,
        group_by="ticker",
        threads=True,
        timeout=BULK_HISTORY_TIMEOUT_SECONDS,
    )

    if df is None or df.empty:
        return {}

    # With group_by="ticker" yfinance returns MultiIndex columns keyed by
    # symbol on the outer level, even for a single symbol. A flat frame is
    # still accepted, but is only unambiguous when one symbol was asked for.
    out: dict[str, pd.DataFrame] = {}
    multi = isinstance(df.columns, pd.MultiIndex)
    available = set(df.columns.get_level_values(0)) if multi else set()
    for sym in symbols:
        if multi:
            if sym not in available:
                continue
            sub = df[sym]
        elif len(symbols) == 1:
            sub = df
        else:
            continue
        # Action columns (Dividends, Stock Splits) are 0 on days the symbol
        # didn't trade, so drop by the price columns only.
        prices = [c for c in ("Open", "High", "Low", "Close") if c in sub.columns]
        sub = sub.dropna(how="all", subset=prices or None)
        sub = finished_bars.drop_unfinished(sub, end_date)
        if not sub.empty:
            out[sym] = sub
    return out
