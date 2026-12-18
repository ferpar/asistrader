"""Yahoo Instruments adapter: Yahoo Finance's search endpoint and yfinance's
`.info`.

This is the only place AsisTrader searches Yahoo or asks it what an
instrument is.
"""

import logging

import httpx
import yfinance as yf

from asistrader.market_data.instruments.port import (
    ETF,
    STOCK,
    InstrumentFacts,
    InstrumentMatch,
    Instruments,
    InstrumentsUnavailableError,
)
from asistrader.market_data.instruments.tradingview import tradingview_code

logger = logging.getLogger(__name__)

SEARCH_URL = "https://query1.finance.yahoo.com/v1/finance/search"
SEARCH_RESULTS = 10
SEARCH_TIMEOUT_SECONDS = 10.0
_SEARCH_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
}

# Yahoo quoteType → our instrument type; other quoteTypes are lower-cased.
_QUOTE_TYPES = {"EQUITY": STOCK, "ETF": ETF}


def to_instrument_type(quote_type: str | None) -> str | None:
    """Our instrument type for a Yahoo `quoteType` ("EQUITY" → "stock")."""
    if not quote_type:
        return None
    return _QUOTE_TYPES.get(quote_type.upper(), quote_type.lower())


def to_listing_country(market: str | None) -> str | None:
    """ISO-2 country of the listing venue from Yahoo's `market`
    ("es_market" → "ES"), or None when it doesn't name one.

    `info["country"]` is the company's domicile (ASML on Nasdaq says
    Netherlands) and must not be used for this.
    """
    prefix, _, suffix = (market or "").partition("_")
    if suffix == "market" and len(prefix) == 2 and prefix.isalpha():
        return prefix.upper()
    return None


def facts_from_info(symbol: str, info: dict) -> InstrumentFacts | None:
    """InstrumentFacts from a yfinance `.info` dict, or None when it describes
    no instrument (yfinance answers unknown symbols with an empty dict or one
    without a `quoteType`).

    The TradingView Code is derived from the Symbol and Yahoo's `exchange`
    (`tradingview.py`); the description is Yahoo's `longBusinessSummary`.
    Yahoo gives no ISIN."""
    if not info or info.get("quoteType") is None:
        return None
    return InstrumentFacts(
        symbol=symbol,
        name=info.get("shortName") or info.get("longName"),
        currency=info.get("currency"),
        instrument_type=to_instrument_type(info.get("quoteType")),
        listing_country=to_listing_country(info.get("market")),
        price_hint=info.get("priceHint"),
        tradingview_code=tradingview_code(symbol, info.get("exchange")),
        description=info.get("longBusinessSummary") or None,
    )


class YahooInstruments(Instruments):
    """Instruments from Yahoo. Stateless: every call goes to Yahoo."""

    def search(self, query: str, instrument_type: str | None = None) -> list[InstrumentMatch]:
        if not query or not query.strip():
            return []

        params = {
            "q": query.strip(),
            "quotesCount": SEARCH_RESULTS,
            "newsCount": 0,
            "enableFuzzyQuery": False,
            "quotesQueryId": "tss_match_phrase_query",
        }
        try:
            with httpx.Client(timeout=SEARCH_TIMEOUT_SECONDS) as client:
                response = client.get(SEARCH_URL, params=params, headers=_SEARCH_HEADERS)
                response.raise_for_status()
                data = response.json()
        except (httpx.HTTPError, ValueError):  # ValueError: a non-JSON body
            logger.warning("Yahoo search for %r failed", query, exc_info=True)
            return []

        matches = [
            InstrumentMatch(
                symbol=quote.get("symbol", ""),
                name=quote.get("shortname") or quote.get("longname"),
                exchange=quote.get("exchange"),
                instrument_type=to_instrument_type(quote.get("quoteType")),
            )
            for quote in data.get("quotes", [])
        ]
        if instrument_type is not None:
            matches = [m for m in matches if m.instrument_type == instrument_type]
        return matches[:SEARCH_RESULTS]

    def get_facts(self, symbol: str) -> InstrumentFacts | None:
        sym = symbol.upper()
        try:
            info = yf.Ticker(sym).info
        except Exception as e:
            logger.exception("Failed to fetch instrument facts for %s", sym)
            raise InstrumentsUnavailableError(str(e) or type(e).__name__) from e
        return facts_from_info(sym, info)
