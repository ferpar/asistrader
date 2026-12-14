"""Service Quotes adapter: live prices from the market-data service
(Tickbase's `POST /v1/quotes`, ADR 0004).

Tickbase caches Quotes for 60 s itself, so this adapter keeps no cache.
"""

import logging
from collections.abc import Sequence

from asistrader.market_data.quotes.port import Quote, QuoteBatch, Quotes
from asistrader.market_data.service_client import ServiceClient, ServiceUnavailableError

logger = logging.getLogger(__name__)

# Tickbase's limit per request.
MAX_SYMBOLS_PER_REQUEST = 500


class ServiceQuotes(Quotes):
    """Quotes from Tickbase. A Symbol Tickbase reports as an error (no price,
    or its fetch from Yahoo failed) is unpriced; when Tickbase itself can't be
    reached, every Symbol asked for is."""

    def __init__(self, client: ServiceClient) -> None:
        self._client = client

    def get_quote(self, symbol: str) -> Quote | None:
        return self.get_quotes([symbol]).get(symbol)

    def get_quotes(self, symbols: Sequence[str]) -> QuoteBatch:
        requested = list(dict.fromkeys(s.upper() for s in symbols))
        quotes: dict[str, Quote] = {}
        for start in range(0, len(requested), MAX_SYMBOLS_PER_REQUEST):
            chunk = requested[start : start + MAX_SYMBOLS_PER_REQUEST]
            quotes.update(self._fetch(chunk))
        return QuoteBatch(
            quotes=quotes,
            unpriced=tuple(s for s in requested if s not in quotes),
        )

    def _fetch(self, symbols: list[str]) -> dict[str, Quote]:
        try:
            body = self._client.post_quotes(symbols)
        except ServiceUnavailableError as e:
            logger.warning("Quotes unavailable for %d symbol(s): %s", len(symbols), e)
            return {}
        out: dict[str, Quote] = {}
        for symbol, quote in (body.get("quotes") or {}).items():
            sym = symbol.upper()
            try:
                out[sym] = Quote(sym, float(quote["price"]), quote.get("currency"))
            except (KeyError, TypeError, ValueError):
                logger.warning("Malformed quote for %s from the market-data service: %r", sym, quote)
        return {s: q for s, q in out.items() if s in symbols}
