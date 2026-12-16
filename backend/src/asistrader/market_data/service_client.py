"""HTTP client for the market-data service, Tickbase (ADR 0004).

The `service` adapters of each capability (`quotes/service.py`,
`instruments/service.py`, `fx/service.py`, `bars/service.py`,
`splits/service.py`, `coverage/service.py`) talk to Tickbase's `/v1`
API through this client. It knows the wire: base URL, the `X-App-Key` header, timeouts, and
that any failure (unreachable, timed out, a non-2xx answer, a body that isn't
JSON) is one `ServiceUnavailableError`. Mapping answers into the port's value
types, and each port's error semantics, belong to the adapters.

Configured from the environment, read once at startup:

    MARKET_DATA_URL=https://tickbase.example.com   # base URL, without /v1
    MARKET_DATA_APP_KEY=<the App key Tickbase gave AsisTrader>

Selecting `service` for a capability without both fails the app's start
(`ServiceNotConfiguredError`). There is no fallback to Yahoo: when Tickbase
is down, the features that read through it report it (ADR 0005).
"""

from __future__ import annotations

import logging
import os
import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

import httpx

logger = logging.getLogger(__name__)

URL_VAR = "MARKET_DATA_URL"
APP_KEY_VAR = "MARKET_DATA_APP_KEY"
APP_KEY_HEADER = "X-App-Key"

# Fail fast when Tickbase is unreachable; give a live Yahoo lookup behind it
# (a cold batch of Quotes, facts of a Symbol it hasn't stored) time to answer.
CONNECT_TIMEOUT_SECONDS = 3.0
READ_TIMEOUT_SECONDS = 30.0
TIMEOUT = httpx.Timeout(READ_TIMEOUT_SECONDS, connect=CONNECT_TIMEOUT_SECONDS)
# Quotes are fetched live for every Symbol asked, ~30 per Yahoo download, and
# the first batch after Tickbase starts also looks up each Symbol's currency
# (~9 s for 30). The frontend asks in chunks of 30 (`fetchPricesInChunks`), so
# 60 s is headroom for a slow Yahoo, not for big batches.
QUOTES_READ_TIMEOUT_SECONDS = 60.0
QUOTES_TIMEOUT = httpx.Timeout(QUOTES_READ_TIMEOUT_SECONDS, connect=CONNECT_TIMEOUT_SECONDS)


class ServiceNotConfiguredError(ValueError):
    """A capability was set to `service` without the service's URL or key."""


class ServiceUnavailableError(Exception):
    """Tickbase couldn't be asked, or didn't answer as its API says it does."""


class ServiceRateLimitedError(ServiceUnavailableError):
    """Tickbase answered 429: asked too often, try again later."""


@dataclass(frozen=True)
class ServiceConfig:
    """Where Tickbase is and the App key AsisTrader calls it with."""

    url: str = ""
    app_key: str = ""

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> ServiceConfig:
        return cls(
            url=(env.get(URL_VAR) or "").strip().rstrip("/"),
            app_key=(env.get(APP_KEY_VAR) or "").strip(),
        )

    def check(self) -> None:
        """Raise `ServiceNotConfiguredError` unless both URL and key are set."""
        missing = [var for var, value in ((URL_VAR, self.url), (APP_KEY_VAR, self.app_key)) if not value]
        if missing:
            raise ServiceNotConfiguredError(
                f"the service adapter needs {URL_VAR} and {APP_KEY_VAR}; "
                f"{' and '.join(missing)} {'is' if len(missing) == 1 else 'are'} not set"
            )


class ServiceClient:
    """Tickbase's `/v1` API, one method per endpoint AsisTrader reads.

    Each method returns the decoded JSON body, or raises
    `ServiceUnavailableError`. Thread-safe: one instance (and its connection
    pool) is shared by every request.
    """

    def __init__(self, config: ServiceConfig, transport: httpx.BaseTransport | None = None) -> None:
        config.check()
        self.config = config
        self._http = httpx.Client(
            base_url=f"{config.url}/v1",
            headers={APP_KEY_HEADER: config.app_key},
            timeout=TIMEOUT,
            transport=transport,
        )

    def post_quotes(self, symbols: Sequence[str]) -> dict[str, Any]:
        """`POST /v1/quotes`: {quotes: {SYM: {price, currency}}, errors: {SYM: {error}}}."""
        return self._request("POST", "/quotes", json={"symbols": list(symbols)}, timeout=QUOTES_TIMEOUT)

    def get_instruments(self, symbols: Sequence[str]) -> dict[str, Any]:
        """`GET /v1/instruments`: {instruments: {SYM: facts}, errors: {SYM: {error}}}."""
        return self._request("GET", "/instruments", params={"symbols": ",".join(symbols)})

    def search_instruments(self, query: str, types: Sequence[str] = (), limit: int = 10) -> dict[str, Any]:
        """`GET /v1/instruments/search`: {results: [{symbol, name, exchange, type}]}."""
        params: list[tuple[str, str | int]] = [("q", query), ("limit", limit)]
        params += [("type", t) for t in types]
        return self._request("GET", "/instruments/search", params=params)

    def get_fx_rates(self, currencies: Sequence[str], since: date, until: date) -> dict[str, Any]:
        """`GET /v1/fx/rates` with `include_prior`: {as_of, rates: {CCY:
        {status, date: [...], rate: [...]}}}, each series led by its latest
        rate before `since` when one is stored."""
        params = {
            "currencies": ",".join(currencies),
            "since": since.isoformat(),
            "until": until.isoformat(),
            "include_prior": "true",
        }
        return self._request("GET", "/fx/rates", params=params)

    def query_bars(
        self,
        symbols: Sequence[str],
        since: date,
        until: date | None,
        fields: Sequence[str],
        include_prior: bool = False,
    ) -> dict[str, Any]:
        """`POST /v1/bars/query`: {as_of, bars: {SYM: {status, date: [...],
        <field>: [...]}}}. With `include_prior`, each series is led by its
        latest bar before `since` when one is stored."""
        body: dict[str, Any] = {"symbols": list(symbols), "since": since.isoformat(), "fields": list(fields)}
        if until is not None:
            body["until"] = until.isoformat()
        if include_prior:
            body["include_prior"] = True
        return self._request("POST", "/bars/query", json=body)

    def get_bar_bounds(self, symbols: Sequence[str]) -> dict[str, Any]:
        """`GET /v1/bars/bounds`: {bounds: {SYM: {status, first, last}}}."""
        return self._request("GET", "/bars/bounds", params={"symbols": ",".join(symbols)})

    def get_splits(self, symbols: Sequence[str]) -> dict[str, Any]:
        """`GET /v1/splits`: {splits: {SYM: {status, splits: [{date, ratio}]}}}."""
        return self._request("GET", "/splits", params={"symbols": ",".join(symbols)})

    def track(
        self, since: date, symbols: Sequence[str] = (), currencies: Sequence[str] = ()
    ) -> dict[str, Any]:
        """`POST /v1/instruments/track`: {symbols: {SYM: {status}}, currencies: {CCY: {status}}}."""
        body = {"symbols": list(symbols), "currencies": list(currencies), "since": since.isoformat()}
        return self._request("POST", "/instruments/track", json=body)

    def _request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        try:
            response = self._http.request(method, path, **kwargs)
        except httpx.TimeoutException as e:
            raise ServiceUnavailableError(f"market-data service timed out on {path}") from e
        except httpx.HTTPError as e:
            raise ServiceUnavailableError(
                f"market-data service unreachable at {self.config.url}: {type(e).__name__}"
            ) from e
        if response.status_code == httpx.codes.UNAUTHORIZED:
            raise ServiceUnavailableError(f"market-data service rejected the app key ({APP_KEY_VAR})")
        if response.status_code == httpx.codes.TOO_MANY_REQUESTS:
            raise ServiceRateLimitedError(f"market-data service rate-limited {path} (429)")
        if not response.is_success:
            raise ServiceUnavailableError(f"market-data service answered {response.status_code} on {path}")
        try:
            body = response.json()
        except ValueError as e:
            raise ServiceUnavailableError(f"market-data service sent a body that isn't JSON on {path}") from e
        if not isinstance(body, dict):
            raise ServiceUnavailableError(f"market-data service sent an unexpected body on {path}")
        return body


_clients: dict[ServiceConfig, ServiceClient] = {}
_clients_lock = threading.Lock()


def shared_client(env: Mapping[str, str] = os.environ) -> ServiceClient:
    """The client for the configured service, built on first use and then
    shared by every capability set to `service`.

    Raises `ServiceNotConfiguredError` if the URL or key is missing.
    """
    config = ServiceConfig.from_env(env)
    config.check()
    with _clients_lock:
        if config not in _clients:
            _clients[config] = ServiceClient(config)
        return _clients[config]
