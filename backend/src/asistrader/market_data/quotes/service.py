"""Service Quotes adapter: the Quotes the market-data service stores
(Tickbase's `POST /v1/quotes`, ADR 0004 and 0010).

Tickbase answers only from the Quotes it stores, refreshed hourly on weekdays
(at :50 UTC; on weekends they stay as of Friday's last refresh), each with
the time it was taken (`as_of`). Reading one costs no call to Yahoo, so this
adapter keeps no cache.
"""

import logging
from collections.abc import Sequence
from datetime import UTC, datetime

from asistrader.market_data.quotes.port import Quote, QuoteBatch, Quotes
from asistrader.market_data.service_client import ServiceClient, ServiceUnavailableError

logger = logging.getLogger(__name__)

# Tickbase's limit per request.
MAX_SYMBOLS_PER_REQUEST = 500


class ServiceQuotes(Quotes):
    """Quotes from Tickbase. A Symbol Tickbase reports as an error (`no_price`,
    or `pending`: no Quote stored yet, its first one queued) is unpriced; when
    Tickbase itself can't be reached, every Symbol asked for is."""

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
                price = float(quote["price"])
            except (KeyError, TypeError, ValueError):
                logger.warning("Malformed quote for %s from the market-data service: %r", sym, quote)
                continue
            out[sym] = Quote(sym, price, quote.get("currency"), _as_of(sym, quote.get("as_of")))
        return {s: q for s, q in out.items() if s in symbols}


def _as_of(symbol: str, value: object) -> datetime | None:
    """Tickbase's `as_of` (ISO 8601, UTC) as an aware UTC datetime.

    Missing or unreadable, the time is unknown (None) rather than "now": a
    price whose time we don't know must not pass for a fresh one, and the
    price itself is still good, so the Symbol stays priced.
    """
    if value is None:
        logger.warning("Quote for %s from the market-data service has no as_of", symbol)
        return None
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        logger.warning("Unreadable as_of for %s from the market-data service: %r", symbol, value)
        return None
    # A time without an offset is UTC, as Tickbase documents.
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)
