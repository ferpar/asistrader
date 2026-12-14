"""A stand-in for Tickbase's `/v1` API, served in-process through
`httpx.MockTransport`, so the service adapters run without a network.

It implements the endpoints AsisTrader's service adapters call, as Tickbase's
README describes them, answering from in-memory tables:

    POST /v1/quotes                  {symbols} → {quotes, errors}
    GET  /v1/instruments?symbols=    → {instruments, errors}
    GET  /v1/instruments/search?q=&type=&limit=  → {results}

Every request must carry `X-App-Key: <APP_KEY>` (401 otherwise). `down`
makes it unreachable; `requests` records every request it received.
"""

from __future__ import annotations

import json

import httpx

from asistrader.market_data.instruments import InstrumentFacts
from asistrader.market_data.service_client import ServiceClient, ServiceConfig

BASE_URL = "http://tickbase.test:8000"
APP_KEY = "test-app-key"


class TickbaseStub:
    def __init__(self) -> None:
        self.prices: dict[str, tuple[float, str | None]] = {}
        self.facts: dict[str, InstrumentFacts] = {}
        self.exchanges: dict[str, str | None] = {}
        self.failing_facts: set[str] = set()
        self.down = False
        self.requests: list[httpx.Request] = []

    # ── given ──

    def given_quote(self, symbol: str, price: float, currency: str | None) -> None:
        self.prices[symbol.upper()] = (price, currency)

    def given_instrument(self, facts: InstrumentFacts, exchange: str | None = None) -> None:
        self.facts[facts.symbol.upper()] = facts
        self.exchanges[facts.symbol.upper()] = exchange

    # ── wiring ──

    def client(self, app_key: str = APP_KEY) -> ServiceClient:
        return ServiceClient(
            ServiceConfig(url=BASE_URL, app_key=app_key),
            transport=httpx.MockTransport(self.handle),
        )

    # ── the API ──

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.down:
            raise httpx.ConnectError("Connection refused", request=request)
        if request.headers.get("X-App-Key") != APP_KEY:
            return httpx.Response(401, json={"detail": "Missing or invalid app key"})
        path = request.url.path
        if request.method == "POST" and path == "/v1/quotes":
            return self._quotes(json.loads(request.content)["symbols"])
        if request.method == "GET" and path == "/v1/instruments":
            return self._instruments(request.url.params["symbols"].split(","))
        if request.method == "GET" and path == "/v1/instruments/search":
            return self._search(
                request.url.params["q"],
                request.url.params.get_list("type"),
                int(request.url.params.get("limit", 10)),
            )
        return httpx.Response(404, json={"detail": "Not Found"})

    @staticmethod
    def _normalize(symbols: list[str]) -> list[str]:
        return list(dict.fromkeys(s.strip().upper() for s in symbols if s.strip()))

    def _quotes(self, symbols: list[str]) -> httpx.Response:
        quotes, errors = {}, {}
        for sym in self._normalize(symbols):
            if sym in self.prices:
                price, currency = self.prices[sym]
                quotes[sym] = {"price": price, "currency": currency}
            else:
                errors[sym] = {"error": "no_price"}
        return httpx.Response(200, json={"quotes": quotes, "errors": errors})

    def _instruments(self, symbols: list[str]) -> httpx.Response:
        instruments, errors = {}, {}
        for sym in self._normalize(symbols):
            if sym in self.failing_facts:
                errors[sym] = {"error": "fetch_failed"}
            elif sym in self.facts:
                f = self.facts[sym]
                instruments[sym] = {
                    "name": f.name,
                    "currency": f.currency,
                    "type": f.instrument_type,
                    "listing_country": f.listing_country,
                    "price_hint": f.price_hint,
                }
            else:
                errors[sym] = {"error": "not_found"}
        return httpx.Response(200, json={"instruments": instruments, "errors": errors})

    def _search(self, q: str, types: list[str], limit: int) -> httpx.Response:
        if not q.strip():
            return httpx.Response(422, json={"detail": "q is blank"})
        needle = q.strip().lower()
        results = [
            {
                "symbol": f.symbol,
                "name": f.name,
                "exchange": self.exchanges.get(sym),
                "type": f.instrument_type,
            }
            for sym, f in self.facts.items()
            if (needle in sym.lower() or needle in (f.name or "").lower())
            and (not types or f.instrument_type in types)
        ]
        return httpx.Response(200, json={"results": results[:limit]})
