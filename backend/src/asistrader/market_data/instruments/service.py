"""Service Instruments adapter: symbol search and instrument facts from the
market-data service (Tickbase's `GET /v1/instruments` and
`GET /v1/instruments/search`, ADR 0004).

Tickbase reports instrument types in the port's vocabulary already ("stock",
"etf", "index", other kinds lower-cased).
"""

import logging
from collections.abc import Mapping
from typing import Any

from asistrader.market_data.instruments.port import (
    InstrumentFacts,
    InstrumentMatch,
    Instruments,
    InstrumentsUnavailableError,
)
from asistrader.market_data.service_client import ServiceClient, ServiceUnavailableError

logger = logging.getLogger(__name__)

SEARCH_RESULTS = 10

# Tickbase's per-Symbol facts errors. `not_found` is an unknown Symbol;
# `fetch_failed` means its lookup on Yahoo failed and retrying may help.
NOT_FOUND = "not_found"


class ServiceInstruments(Instruments):
    """Instruments from Tickbase."""

    def __init__(self, client: ServiceClient) -> None:
        self._client = client

    def search(self, query: str, instrument_type: str | None = None) -> list[InstrumentMatch]:
        if not query or not query.strip():
            return []
        types = [instrument_type] if instrument_type is not None else []
        try:
            body = self._client.search_instruments(query.strip(), types=types, limit=SEARCH_RESULTS)
        except ServiceUnavailableError as e:
            logger.warning("Instrument search for %r unavailable: %s", query, e)
            return []
        matches = [
            InstrumentMatch(
                symbol=result["symbol"],
                name=result.get("name"),
                exchange=result.get("exchange"),
                instrument_type=result.get("type"),
            )
            for result in body.get("results") or []
            if isinstance(result, dict) and result.get("symbol")
        ]
        if instrument_type is not None:
            matches = [m for m in matches if m.instrument_type == instrument_type]
        return matches[:SEARCH_RESULTS]

    def get_facts(self, symbol: str) -> InstrumentFacts | None:
        sym = symbol.upper()
        try:
            body = self._client.get_instruments([sym])
        except ServiceUnavailableError as e:
            logger.warning("Instrument facts for %s unavailable: %s", sym, e)
            raise InstrumentsUnavailableError(str(e)) from e

        facts = (body.get("instruments") or {}).get(sym)
        if facts is not None:
            return facts_from_answer(sym, facts)
        error = ((body.get("errors") or {}).get(sym) or {}).get("error")
        if error == NOT_FOUND:
            return None
        reason = f"market-data service could not look {sym} up ({error or 'no answer for it'})"
        logger.warning("Instrument facts for %s unavailable: %s", sym, reason)
        raise InstrumentsUnavailableError(reason)


def facts_from_answer(symbol: str, facts: Mapping[str, Any]) -> InstrumentFacts:
    """An Instrument's facts as Tickbase's `GET /v1/instruments` answers them."""
    return InstrumentFacts(
        symbol=symbol,
        name=facts.get("name"),
        currency=facts.get("currency"),
        instrument_type=facts.get("type"),
        listing_country=facts.get("listing_country"),
        price_hint=facts.get("price_hint"),
        tradingview_code=facts.get("tradingview_code"),
        isin=facts.get("isin"),
        description=facts.get("description"),
    )
