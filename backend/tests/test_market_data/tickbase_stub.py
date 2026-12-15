"""A stand-in for Tickbase's `/v1` API, served in-process through
`httpx.MockTransport`, so the service adapters run without a network.

It implements the endpoints AsisTrader's service adapters call, as Tickbase's
README describes them, answering from in-memory tables:

    POST /v1/quotes                  {symbols} → {quotes, errors}
    GET  /v1/instruments?symbols=    → {instruments, errors}
    GET  /v1/instruments/search?q=&type=&limit=  → {results}
    GET  /v1/fx/rates?currencies=&since=&until=&include_prior=  → {as_of, rates}
    POST /v1/instruments/track       {symbols, currencies, since} → {symbols, currencies}

FX: a currency given a rate is tracked and loaded (`ok`); one only tracked
through `track` is `pending`, with no rates (Tickbase loads it in the
background); any other is `untracked`.

Every request must carry `X-App-Key: <APP_KEY>` (401 otherwise). `down`
makes it unreachable; `requests` records every request it received.
"""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import date, timedelta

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
        self.fx_rates: dict[str, dict[date, float]] = defaultdict(dict)
        self.tracked_currencies: set[str] = set()
        self.down = False
        self.requests: list[httpx.Request] = []

    # ── given ──

    def given_quote(self, symbol: str, price: float, currency: str | None) -> None:
        self.prices[symbol.upper()] = (price, currency)

    def given_instrument(self, facts: InstrumentFacts, exchange: str | None = None) -> None:
        self.facts[facts.symbol.upper()] = facts
        self.exchanges[facts.symbol.upper()] = exchange

    def given_rate(self, currency: str, day: date, rate_to_usd: float) -> None:
        self.fx_rates[currency][day] = rate_to_usd
        self.tracked_currencies.add(currency)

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
        if request.method == "GET" and path == "/v1/fx/rates":
            params = request.url.params
            return self._fx_rates(
                params["currencies"].split(","),
                date.fromisoformat(params["since"]),
                date.fromisoformat(params["until"]) if "until" in params else None,
                params.get("include_prior") == "true",
            )
        if request.method == "POST" and path == "/v1/instruments/track":
            body = json.loads(request.content)
            return self._track(body.get("symbols", []), body.get("currencies", []))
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

    def _fx_rates(
        self, currencies: list[str], since: date, until: date | None, include_prior: bool
    ) -> httpx.Response:
        rates: dict[str, dict] = {}
        as_of: date | None = None
        for currency in dict.fromkeys(c.strip() for c in currencies if c.strip()):
            pair, divisor = SUBUNITS.get(currency, (currency, 1.0))
            if pair == "USD":
                last_finished = date.today() - timedelta(days=1)
                days = _weekdays(since, min(until or last_finished, last_finished))
                rates[currency] = {
                    "status": "ok",
                    "date": [d.isoformat() for d in days],
                    "rate": [1.0 / divisor] * len(days),
                }
                continue
            if pair not in self.tracked_currencies:
                rates[currency] = {"status": "untracked", "date": [], "rate": []}
                continue
            stored = sorted(self.fx_rates.get(pair, {}).items())
            found = [(d, r) for d, r in stored if since <= d and (until is None or d <= until)]
            if include_prior:
                found = [(d, r) for d, r in stored if d < since][-1:] + found
            rates[currency] = {
                "status": "ok" if stored else "pending",
                "date": [d.isoformat() for d, _ in found],
                "rate": [r / divisor for _, r in found],
            }
            if found and (as_of is None or found[-1][0] > as_of):
                as_of = found[-1][0]
        return httpx.Response(
            200, json={"as_of": as_of.isoformat() if as_of else None, "rates": rates}
        )

    def _track(self, symbols: list[str], currencies: list[str]) -> httpx.Response:
        currency_statuses = {}
        for currency in currencies:
            pair, _ = SUBUNITS.get(currency, (currency, 1.0))
            if pair != "USD":
                self.tracked_currencies.add(pair)
            loaded = pair == "USD" or bool(self.fx_rates.get(pair))
            currency_statuses[currency] = {"status": "ready" if loaded else "queued"}
        return httpx.Response(
            200,
            json={
                "symbols": {
                    s: {"status": "ready" if s in self.facts else "not_found"}
                    for s in self._normalize(symbols)
                },
                "currencies": currency_statuses,
            },
        )


# Sub-unit currencies Tickbase derives from their parent.
SUBUNITS = {"GBp": ("GBP", 100.0), "GBX": ("GBP", 100.0)}


def _weekdays(start: date, end: date) -> list[date]:
    out, day = [], start
    while day <= end:
        if day.weekday() < 5:
            out.append(day)
        day += timedelta(days=1)
    return out
