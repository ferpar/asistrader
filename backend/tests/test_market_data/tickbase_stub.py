"""A stand-in for Tickbase's `/v1` API, served in-process through
`httpx.MockTransport`, so the service adapters run without a network.

It implements the endpoints AsisTrader's service adapters call, as Tickbase's
README describes them, answering from in-memory tables:

    POST /v1/quotes                  {symbols} → {quotes: {price, currency, as_of}, errors}
    GET  /v1/instruments?symbols=    → {instruments, errors}
    GET  /v1/instruments/search?q=&type=&limit=  → {results}
    GET  /v1/fx/rates?currencies=&since=&until=&include_prior=  → {as_of, rates}
    POST /v1/instruments/track       {symbols, currencies, since} → {symbols, currencies}
    POST /v1/bars/query              {symbols, since, until?, fields, include_prior?} → {as_of, bars}
    GET  /v1/bars/bounds?symbols=    → {bounds}
    GET  /v1/splits?symbols=         → {splits}

Quotes are what Tickbase stores: each with the time it was taken (`as_of`,
ISO 8601 UTC with a `Z`); a Symbol with none stored yet is `pending`
(`pending_quote`), any other `no_price`.

Two tables: what Tickbase has *stored* (`given_bars`, `given_split`,
`given_rate`: tracked and loaded) and the *market* it loads from when
tracking (`list_instrument`, `list_rate`; Yahoo, for the real one).

Symbols: tracking one the market lists stores its bars from `since` (the
inline load) and answers `ready`; one whose load fails (`fail_load`) stays
tracked but unloaded (`queued`, then `pending` to reads); one the market
doesn't list is `not_found` and not tracked. Reads report a Symbol
`untracked`, `pending` or `ok`. There is no inline limit.

FX: a currency given a rate is tracked and loaded (`ok`). Tracking a
currency, or a Symbol quoted in it, queues its load (`queued`), as Tickbase
always does; the queued loads run before the stub answers its next request
(a quick worker), copying the market's rates from `since`. Until a load
finds rates (`fail_rates`, or none listed) the currency is `pending`; one
never tracked is `untracked`.

Every request must carry `X-App-Key: <APP_KEY>` (401 otherwise). `down`
makes it unreachable; `requests` records every request it received. Like
Tickbase, it rejects requests over its limits with a 422.
"""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta

import httpx

from asistrader.market_data.bars import Bar
from asistrader.market_data.instruments import InstrumentFacts
from asistrader.market_data.service_client import ServiceClient, ServiceConfig

BASE_URL = "http://tickbase.test:8000"
APP_KEY = "test-app-key"

# Tickbase's limits per request.
MAX_SYMBOLS = 500
MAX_CURRENCIES = 100
MAX_FACTS_SYMBOLS = 100

BAR_FIELDS = ("open", "high", "low", "close", "adj_close", "volume")


# `given_quote`'s default time: the moment the Quote is given.
_NOW = object()


class TickbaseStub:
    def __init__(self) -> None:
        self.prices: dict[str, tuple[float, str | None, datetime | None]] = {}
        self.pending_quotes: set[str] = set()
        self.facts: dict[str, InstrumentFacts] = {}
        self.exchanges: dict[str, str | None] = {}
        self.failing_facts: set[str] = set()
        # Stored.
        self.fx_rates: dict[str, dict[date, float]] = defaultdict(dict)
        self.tracked_currencies: set[str] = set()
        self.fx_loaded: set[str] = set()
        self.bars: dict[str, dict[date, Bar]] = defaultdict(dict)
        self.splits: dict[str, dict[date, float]] = defaultdict(dict)
        self.tracked_symbols: dict[str, date] = {}
        self.loaded_symbols: set[str] = set()
        # The market.
        self.market_bars: dict[str, dict[date, Bar]] = defaultdict(dict)
        self.market_rates: dict[str, dict[date, float]] = defaultdict(dict)
        self.failing_loads: set[str] = set()
        self.failing_rates: set[str] = set()
        # Symbols and currencies whose `track` Tickbase answers with 429.
        self.rate_limited_track: set[str] = set()
        self._fx_jobs: dict[str, date] = {}
        self.down = False
        self.requests: list[httpx.Request] = []

    # ── given: stored ──

    def given_quote(
        self, symbol: str, price: float, currency: str | None, as_of: datetime | None | object = _NOW
    ) -> None:
        """A stored Quote, taken at `as_of` (now by default; None leaves the
        field out of the reply, as a Tickbase without it would)."""
        taken = datetime.now(UTC).replace(microsecond=0) if as_of is _NOW else as_of
        self.prices[symbol.upper()] = (price, currency, taken)  # type: ignore[assignment]

    def pending_quote(self, symbol: str) -> None:
        """No Quote stored yet for `symbol`; its first refresh is queued."""
        self.pending_quotes.add(symbol.upper())

    def given_instrument(self, facts: InstrumentFacts, exchange: str | None = None) -> None:
        self.facts[facts.symbol.upper()] = facts
        self.exchanges[facts.symbol.upper()] = exchange

    def given_rate(self, currency: str, day: date, rate_to_usd: float) -> None:
        self.fx_rates[currency][day] = rate_to_usd
        self.tracked_currencies.add(currency)
        self.fx_loaded.add(currency)

    def given_tracked(self, symbol: str, since: date = date(1990, 1, 1)) -> None:
        """Tracked and loaded, with whatever is stored for it."""
        sym = symbol.upper()
        self.tracked_symbols[sym] = min(since, self.tracked_symbols.get(sym, since))
        self.loaded_symbols.add(sym)

    def given_bars(self, symbol: str, bars: Iterable[Bar]) -> None:
        self.given_tracked(symbol)
        self.bars[symbol.upper()].update({b.date: b for b in bars})

    def given_split(self, symbol: str, day: date, ratio: float) -> None:
        self.given_tracked(symbol)
        self.splits[symbol.upper()][day] = ratio

    # ── given: the market ──

    def list_instrument(self, facts: InstrumentFacts, bars: Iterable[Bar] = ()) -> None:
        """Make the market know an Instrument: its facts and its bars."""
        self.given_instrument(facts)
        self.market_bars[facts.symbol.upper()].update({b.date: b for b in bars})

    def list_rate(self, currency: str, day: date, rate_to_usd: float) -> None:
        self.market_rates[currency][day] = rate_to_usd

    def fail_load(self, symbol: str) -> None:
        """Make loading `symbol`'s history fail (Tickbase queues it)."""
        self.failing_loads.add(symbol.upper())

    def rate_limit_track(self, key: str) -> None:
        """Answer `track` with 429 whenever it names `key` (a Symbol or a currency)."""
        self.rate_limited_track.add(key)  # Symbols upper-case, currency codes as written

    def fail_rates(self, currency: str) -> None:
        self.failing_rates.add(currency)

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
        self._run_fx_jobs()
        path, params = request.url.path, request.url.params
        if request.method == "POST" and path == "/v1/quotes":
            return self._quotes(json.loads(request.content)["symbols"])
        if request.method == "GET" and path == "/v1/instruments":
            return self._instruments(params["symbols"].split(","))
        if request.method == "GET" and path == "/v1/instruments/search":
            return self._search(params["q"], params.get_list("type"), int(params.get("limit", 10)))
        if request.method == "GET" and path == "/v1/fx/rates":
            return self._fx_rates(
                params["currencies"].split(","),
                date.fromisoformat(params["since"]),
                date.fromisoformat(params["until"]) if "until" in params else None,
                params.get("include_prior") == "true",
            )
        if request.method == "POST" and path == "/v1/instruments/track":
            body = json.loads(request.content)
            return self._track(
                body.get("symbols", []), body.get("currencies", []), date.fromisoformat(body["since"])
            )
        if request.method == "POST" and path == "/v1/bars/query":
            body = json.loads(request.content)
            return self._bars_query(
                body["symbols"],
                date.fromisoformat(body["since"]),
                date.fromisoformat(body["until"]) if body.get("until") else None,
                body["fields"],
                bool(body.get("include_prior", False)),
            )
        if request.method == "GET" and path == "/v1/bars/bounds":
            return self._bounds(params["symbols"].split(","))
        if request.method == "GET" and path == "/v1/splits":
            return self._splits(params["symbols"].split(","))
        return httpx.Response(404, json={"detail": "Not Found"})

    @staticmethod
    def _normalize(symbols: list[str]) -> list[str]:
        return list(dict.fromkeys(s.strip().upper() for s in symbols if s.strip()))

    @staticmethod
    def _too_many(kind: str, limit: int) -> httpx.Response:
        return httpx.Response(422, json={"detail": f"At most {limit} {kind} per request"})

    def _status(self, symbol: str) -> str:
        if symbol not in self.tracked_symbols:
            return "untracked"
        return "ok" if symbol in self.loaded_symbols else "pending"

    def _quotes(self, symbols: list[str]) -> httpx.Response:
        quotes, errors = {}, {}
        for sym in self._normalize(symbols):
            if sym in self.prices:
                price, currency, as_of = self.prices[sym]
                quotes[sym] = {"price": price, "currency": currency}
                if as_of is not None:
                    quotes[sym]["as_of"] = as_of.astimezone(UTC).isoformat().replace("+00:00", "Z")
            elif sym in self.pending_quotes:
                errors[sym] = {"error": "pending"}
            else:
                errors[sym] = {"error": "no_price"}
        return httpx.Response(200, json={"quotes": quotes, "errors": errors})

    def _instruments(self, symbols: list[str]) -> httpx.Response:
        wanted = self._normalize(symbols)
        if len(wanted) > MAX_FACTS_SYMBOLS:
            return self._too_many("symbols", MAX_FACTS_SYMBOLS)
        instruments, errors = {}, {}
        for sym in wanted:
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
                    "exchange": self.exchanges.get(sym),
                    "tradingview_code": f.tradingview_code,
                    "description": f.description,
                    "isin": f.isin,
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
        codes = list(dict.fromkeys(c.strip() for c in currencies if c.strip()))
        if len(codes) > MAX_CURRENCIES:
            return self._too_many("currencies", MAX_CURRENCIES)
        rates: dict[str, dict] = {}
        as_of: date | None = None
        for currency in codes:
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
                "status": "ok" if pair in self.fx_loaded else "pending",
                "date": [d.isoformat() for d, _ in found],
                "rate": [r / divisor for _, r in found],
            }
            if found and (as_of is None or found[-1][0] > as_of):
                as_of = found[-1][0]
        return httpx.Response(
            200, json={"as_of": as_of.isoformat() if as_of else None, "rates": rates}
        )

    def _track(self, symbols: list[str], currencies: list[str], since: date) -> httpx.Response:
        named = {s.strip().upper() for s in symbols} | {c.strip() for c in currencies}
        if named & self.rate_limited_track:
            return httpx.Response(429, json={"detail": "Too many requests"})
        wanted = self._normalize(symbols)
        if len(wanted) > MAX_SYMBOLS:
            return self._too_many("symbols", MAX_SYMBOLS)
        codes = list(dict.fromkeys(c.strip() for c in currencies if c.strip()))
        if len(codes) > MAX_CURRENCIES:
            return self._too_many("currencies", MAX_CURRENCIES)
        symbol_statuses = {s: {"status": self._track_symbol(s, since)} for s in wanted}
        return httpx.Response(
            200,
            json={
                "symbols": symbol_statuses,
                "currencies": {c: {"status": self._track_currency(c, since)} for c in codes},
            },
        )

    def _track_symbol(self, symbol: str, since: date) -> str:
        facts = self.facts.get(symbol)
        if facts is None:
            self.tracked_symbols.pop(symbol, None)
            return "not_found"
        self.tracked_symbols[symbol] = min(since, self.tracked_symbols.get(symbol, since))
        if facts.currency:
            self._track_currency(facts.currency, since)
        if symbol in self.failing_loads:
            return "queued"
        listed = self.market_bars.get(symbol, {})
        self.bars[symbol].update({d: b for d, b in listed.items() if d >= since})
        self.splits.setdefault(symbol, {})
        self.loaded_symbols.add(symbol)
        return "ready"

    def _track_currency(self, currency: str, since: date) -> str:
        pair, _ = SUBUNITS.get(currency, (currency, 1.0))
        if pair == "USD":
            return "ready"
        self.tracked_currencies.add(pair)
        listed = {d for d in self.market_rates.get(pair, {}) if d >= since}
        if pair in self.fx_loaded and listed <= set(self.fx_rates.get(pair, {})):
            return "ready"
        self._fx_jobs[pair] = min(since, self._fx_jobs.get(pair, since))
        return "queued"

    def _run_fx_jobs(self) -> None:
        """The worker: load each queued currency's listed rates."""
        for pair, since in list(self._fx_jobs.items()):
            del self._fx_jobs[pair]
            listed = self.market_rates.get(pair, {})
            if pair in self.failing_rates or not listed:
                continue
            self.fx_rates[pair].update({d: r for d, r in listed.items() if d >= since})
            self.fx_loaded.add(pair)

    def _bars_query(
        self, symbols: list[str], since: date, until: date | None, fields: list[str], include_prior: bool
    ) -> httpx.Response:
        wanted = self._normalize(symbols)
        if len(wanted) > MAX_SYMBOLS:
            return self._too_many("symbols", MAX_SYMBOLS)
        if not fields or any(f not in BAR_FIELDS for f in fields):
            return httpx.Response(422, json={"detail": "bad fields"})
        out: dict[str, dict] = {}
        as_of: date | None = None
        for sym in wanted:
            status = self._status(sym)
            stored = sorted(self.bars.get(sym, {}).items()) if status != "untracked" else []
            found = [b for d, b in stored if since <= d and (until is None or d <= until)]
            if include_prior:
                found = [b for d, b in stored if d < since][-1:] + found
            out[sym] = {"status": status, "date": [b.date.isoformat() for b in found]}
            for f in fields:
                values = [getattr(b, f) for b in found]
                out[sym][f] = [int(v) if f == "volume" and v is not None else v for v in values]
            if found and (as_of is None or found[-1].date > as_of):
                as_of = found[-1].date
        return httpx.Response(
            200, json={"as_of": as_of.isoformat() if as_of else None, "bars": out}
        )

    def _bounds(self, symbols: list[str]) -> httpx.Response:
        wanted = self._normalize(symbols)
        if len(wanted) > MAX_SYMBOLS:
            return self._too_many("symbols", MAX_SYMBOLS)
        out = {}
        for sym in wanted:
            status = self._status(sym)
            days = sorted(self.bars.get(sym, {})) if status != "untracked" else []
            out[sym] = {
                "status": status,
                "first": days[0].isoformat() if days else None,
                "last": days[-1].isoformat() if days else None,
            }
        return httpx.Response(200, json={"bounds": out})

    def _splits(self, symbols: list[str]) -> httpx.Response:
        wanted = self._normalize(symbols)
        if len(wanted) > MAX_SYMBOLS:
            return self._too_many("symbols", MAX_SYMBOLS)
        out = {}
        for sym in wanted:
            status = self._status(sym)
            events = sorted(self.splits.get(sym, {}).items()) if status != "untracked" else []
            out[sym] = {
                "status": status,
                "splits": [{"date": d.isoformat(), "ratio": float(r)} for d, r in events],
            }
        return httpx.Response(200, json={"splits": out})


# Sub-unit currencies Tickbase derives from their parent.
SUBUNITS = {"GBp": ("GBP", 100.0), "GBX": ("GBP", 100.0)}


def _weekdays(start: date, end: date) -> list[date]:
    out, day = [], start
    while day <= end:
        if day.weekday() < 5:
            out.append(day)
        day += timedelta(days=1)
    return out
