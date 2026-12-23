"""Yahoo Quotes adapter: live prices from yfinance (local development).

This is the only place AsisTrader asks yfinance for a Quote. Every Quote is
stamped with the time it was fetched, and a cached Quote keeps that stamp, so
the port has one shape in both modes (ADR 0010).
"""

import logging
import threading
import time
from collections.abc import Sequence
from datetime import UTC, datetime

import pandas as pd
import yfinance as yf
from sqlalchemy.orm import Session

from asistrader.market_data.quotes.port import Quote, QuoteBatch, Quotes
from asistrader.models.db import Ticker

logger = logging.getLogger(__name__)


# ── Batch-price scaling ──
#
# yfinance's `yf.download(symbols, threads=True)` is *parallel HTTP*, not a
# truly-batched URL call. With 50+ symbols Yahoo rate-limits aggressively, so
# we chunk the request and cache results briefly to keep navigation snappy.
PRICE_CHUNK_SIZE = 30
PRICE_CACHE_TTL_SECONDS = 60
# Cap how long a single chunk may block. These calls run on a worker thread, so
# an unbounded one holds that thread until Yahoo answers or the socket dies.
PRICE_FETCH_TIMEOUT_SECONDS = 20

_PRICE_CACHE: dict[str, tuple[float, Quote]] = {}  # symbol → (expires_at, quote)
_PRICE_CACHE_LOCK = threading.Lock()


def _cache_get(symbol: str) -> Quote | None:
    with _PRICE_CACHE_LOCK:
        entry = _PRICE_CACHE.get(symbol)
        if entry is None:
            return None
        expires_at, quote = entry
        if time.monotonic() >= expires_at:
            _PRICE_CACHE.pop(symbol, None)
            return None
        return quote


def _cache_put(symbol: str, quote: Quote) -> None:
    with _PRICE_CACHE_LOCK:
        _PRICE_CACHE[symbol] = (
            time.monotonic() + PRICE_CACHE_TTL_SECONDS,
            quote,
        )


def clear_cache() -> None:
    """Test helper — wipe the in-process cache."""
    with _PRICE_CACHE_LOCK:
        _PRICE_CACHE.clear()


def _fetch_chunk(
    symbols: list[str], currencies: dict[str, str | None]
) -> dict[str, Quote]:
    """Fetch one chunk via yf.download. Returns the symbols it could price."""
    out: dict[str, Quote] = {}
    try:
        df = yf.download(
            tickers=symbols,
            period="1d",
            progress=False,
            group_by="ticker",
            auto_adjust=False,
            threads=True,
            timeout=PRICE_FETCH_TIMEOUT_SECONDS,
        )
    except Exception:
        logger.exception("Batch yfinance download failed for %s", symbols)
        return out
    fetched_at = datetime.now(UTC)

    if df is None or df.empty:
        return out

    for sym in symbols:
        try:
            # Pick the sub-frame by the frame's shape, not by how many symbols
            # were asked for: current yfinance returns (ticker, field)
            # MultiIndex columns even for a single symbol, while older
            # versions (and stubs) return flat OHLCV.
            if isinstance(df.columns, pd.MultiIndex):
                if sym not in df.columns.get_level_values(0):
                    continue
                sub = df[sym]
            else:
                sub = df
            # yfinance occasionally returns a sub-frame with no "Close" level
            # for thinly-traded or delisted symbols — skip rather than throw.
            if "Close" not in sub.columns:
                continue
            close_series = sub["Close"].dropna()
            if close_series.empty:
                continue
            last_price = float(close_series.iloc[-1])
            currency = currencies.get(sym)
            if currency is None:
                # Rare: ticker not in our DB. Pay one fast_info round-trip.
                try:
                    currency = yf.Ticker(sym).fast_info.get("currency")
                except Exception:
                    currency = None
            out[sym] = Quote(sym, last_price, currency, fetched_at)
        except Exception:
            logger.exception("Failed to extract batch price for %s", sym)

    return out


class YahooQuotes(Quotes):
    """Quotes from yfinance.

    Bound to the caller's session (or None) because a batch looks up
    currencies in the local `tickers` table, and must hand the session's
    connection back before going to the network.
    """

    def __init__(self, db: Session | None = None) -> None:
        self._db = db

    def get_quote(self, symbol: str) -> Quote | None:
        """Live price via `fast_info`. Uncached: the trade form and a strategy
        draft want the freshest price, and ask for one symbol at a time."""
        sym = symbol.upper()
        try:
            fast_info = yf.Ticker(sym).fast_info
            price = fast_info.get("lastPrice") or fast_info.get("regularMarketPrice")
            if price is None:
                return None
            return Quote(sym, float(price), fast_info.get("currency", "USD"), datetime.now(UTC))
        except Exception:
            logger.exception("Failed to get current price for %s", sym)
            return None

    def get_quotes(self, symbols: Sequence[str]) -> QuoteBatch:
        """Latest close of today's session for each symbol.

        Uses `yf.download(period="1d")` which is yfinance's parallel-fetch path
        (one HTTP request per symbol, but fired concurrently via threads). To
        avoid swamping Yahoo's rate limiter at scale, the symbol list is split
        into chunks of `PRICE_CHUNK_SIZE`, processed sequentially. Each quote
        is cached for `PRICE_CACHE_TTL_SECONDS`, so a flurry of /prices calls
        during navigation only pays the network cost once; a cached Quote keeps
        the time it was fetched.

        Currency is sourced from the local `tickers` table when bound to a
        session (avoids a per-symbol metadata round-trip). For symbols not in
        the DB, falls back to fetching currency individually via fast_info.
        """
        if not symbols:
            return QuoteBatch()

        upper_symbols = [s.upper() for s in symbols]
        quotes: dict[str, Quote] = {}

        # Serve cached entries; collect the rest for fetching.
        to_fetch: list[str] = []
        for sym in upper_symbols:
            cached = _cache_get(sym)
            if cached is not None:
                quotes[sym] = cached
            else:
                to_fetch.append(sym)

        if to_fetch:
            currencies = self._currencies(to_fetch)

            # Chunked fetches keep concurrent yfinance requests bounded.
            for start in range(0, len(to_fetch), PRICE_CHUNK_SIZE):
                chunk = to_fetch[start : start + PRICE_CHUNK_SIZE]
                for sym, quote in _fetch_chunk(chunk, currencies).items():
                    quotes[sym] = quote
                    # Only priced symbols are cached; the rest (e.g. transient
                    # Yahoo errors) are retried on the next call.
                    _cache_put(sym, quote)

        return QuoteBatch(
            quotes=quotes,
            unpriced=tuple(dict.fromkeys(s for s in upper_symbols if s not in quotes)),
        )

    def _currencies(self, symbols: list[str]) -> dict[str, str | None]:
        """Currencies of `symbols` known to the `tickers` table, then release
        the session's connection."""
        if self._db is None:
            return {}
        rows = (
            self._db.query(Ticker.symbol, Ticker.currency)
            .filter(Ticker.symbol.in_(symbols))
            .all()
        )
        currencies = {sym: ccy for sym, ccy in rows}
        # Hand the pooled connection back before touching the network. The
        # yfinance calls that follow can run for tens of seconds, and holding a
        # connection across them is what exhausts the pool: enough concurrent
        # price requests and every other endpoint — including the auth
        # dependency behind /me and /login — blocks waiting for a connection
        # that is doing nothing but sitting on an HTTP round-trip.
        # `currencies` is already materialised into plain values, so nothing
        # after this needs the session.
        self._db.commit()
        return currencies
