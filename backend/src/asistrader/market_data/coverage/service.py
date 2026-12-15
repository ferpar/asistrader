"""Service Coverage adapter: tracking on the market-data service (Tickbase's
`POST /v1/instruments/track`, ADR 0004).

Tickbase keeps every tracked Symbol and currency fresh itself (its Nightly
Run), so tracking here is a cheap coverage request. Tickbase loads the first
few Symbols that need it before answering and queues the rest; it loads FX
rates in the background, always. Its answer maps onto `TrackStatus` so:

  * Symbol `ready`: its history from `since` is readable → ok.
  * Symbol `not_found`: the source doesn't know it → ok with nothing stored,
    the port's rule for an unknown Symbol.
  * Symbol `queued`: Tickbase couldn't load it before answering (its load
    failed, or more Symbols needed one than it loads inline) and will in the
    background → an error saying so, since its history isn't readable yet.
  * currency `ready` or `queued` → ok. `queued` is Tickbase's normal answer
    for a currency it hasn't loaded; FX reads report it `pending` until then
    (`fx.service.ServiceFx`). A currency's load failing never shows here.
  * Tickbase unreachable, or answering what can't be read → an error on
    every Symbol and currency of that request. `track` never raises.

`stored` is always 0: Tickbase doesn't say how many bars or rates it stored.

Tickbase tracks each Symbol's currency itself. The report lists those
currencies after the requested ones, from the Symbols' facts, which tracking
also refreshes: AsisTrader's copy of them in `tickers` is updated from
Tickbase's facts for every Symbol Tickbase knows (ADR 0004), in bulk.

**The tracked set.** Each process remembers which Symbols (and currencies)
Tickbase reported `ready`, and from which `since`, so the page-load sync
doesn't send hundreds of Symbols each time: a Symbol already tracked from
`since` or earlier isn't sent again (nor are its facts refreshed). A Symbol
Tickbase didn't know isn't asked about again for an hour. The Bars and Splits
service adapters share the set: a read that finds a remembered Symbol
`untracked` forgets it and tracks it again (`track_symbols`).
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from asistrader.market_data.coverage.port import Coverage, CoverageReport, TrackStatus
from asistrader.market_data.instruments.port import InstrumentFacts
from asistrader.market_data.instruments.service import facts_from_answer
from asistrader.market_data.service_client import (
    ServiceClient,
    ServiceRateLimitedError,
    ServiceUnavailableError,
)

logger = logging.getLogger(__name__)

# Tickbase's limits per request.
MAX_TRACK_SYMBOLS = 500
MAX_TRACK_CURRENCIES = 100
MAX_FACTS_SYMBOLS = 100

READY = "ready"
QUEUED = "queued"
NOT_FOUND = "not_found"

# Read statuses (bars/query, bars/bounds, splits).
PENDING = "pending"
UNTRACKED = "untracked"

# A Symbol a read finds untracked is tracked from the read's start; one open
# towards the past from here (as the FX service adapter does).
EARLIEST_TRACKED = date(2000, 1, 1)

QUEUED_REASON = "queued on the market-data service: its history loads in the background"

# How long a Symbol Tickbase didn't know is left alone before it's asked
# about again: each ask makes Tickbase look it up on Yahoo.
UNKNOWN_FOR_SECONDS = 3600.0


class _SinceMap:
    """Keys (Symbols or currencies) with the earliest `since` Tickbase has
    reported them `ready` from."""

    def __init__(self) -> None:
        self._since: dict[str, date] = {}

    def covered(self, keys: Iterable[str], since: date) -> set[str]:
        return {k for k in keys if k in self._since and self._since[k] <= since}

    def remember(self, keys: Iterable[str], since: date) -> None:
        for k in keys:
            self._since[k] = min(since, self._since.get(k, since))

    def forget(self, keys: Iterable[str]) -> None:
        for k in keys:
            self._since.pop(k, None)


class TrackedSet:
    """What this process knows Tickbase tracks. Thread-safe: one instance per
    client, shared by the Coverage, Bars and Splits service adapters."""

    def __init__(self, clock: Any = time.monotonic) -> None:
        self._lock = threading.Lock()
        self._clock = clock
        self._symbols = _SinceMap()
        self._currencies = _SinceMap()
        self._unknown: dict[str, float] = {}

    def symbols_covered(self, symbols: Iterable[str], since: date) -> set[str]:
        with self._lock:
            return self._symbols.covered(symbols, since)

    def currencies_covered(self, currencies: Iterable[str], since: date) -> set[str]:
        with self._lock:
            return self._currencies.covered(currencies, since)

    def recently_unknown(self, symbols: Iterable[str]) -> set[str]:
        now = self._clock()
        with self._lock:
            return {s for s in symbols if now - self._unknown.get(s, float("-inf")) < UNKNOWN_FOR_SECONDS}

    def record_symbols(self, statuses: Mapping[str, str], since: date) -> None:
        now = self._clock()
        with self._lock:
            self._symbols.remember([s for s, st in statuses.items() if st == READY], since)
            for symbol, status in statuses.items():
                if status == NOT_FOUND:
                    self._unknown[symbol] = now
                else:
                    self._unknown.pop(symbol, None)

    def record_currencies(self, statuses: Mapping[str, str], since: date) -> None:
        with self._lock:
            self._currencies.remember([c for c, st in statuses.items() if st == READY], since)

    def forget_symbols(self, symbols: Iterable[str]) -> None:
        with self._lock:
            self._symbols.forget(symbols)


_tracked_sets: dict[ServiceClient, TrackedSet] = {}
_tracked_sets_lock = threading.Lock()


def tracked_set(client: ServiceClient) -> TrackedSet:
    """The tracked set of `client`'s Tickbase, shared by every service adapter
    built on that client."""
    with _tracked_sets_lock:
        return _tracked_sets.setdefault(client, TrackedSet())


def track_symbols(
    client: ServiceClient, symbols: Sequence[str], since: date
) -> dict[str, str]:
    """Track `symbols` (upper-cased, deduplicated) on Tickbase from `since`,
    for a read that found them untracked. Returns each one's status (`ready`,
    `queued`, `not_found`) and records it in the tracked set.

    Raises `ServiceUnavailableError` (the reader maps it to its own error)
    when Tickbase can't be asked or answers what can't be read.
    """
    tracked = tracked_set(client)
    statuses: dict[str, str] = {}
    for chunk in _chunks(list(symbols), MAX_TRACK_SYMBOLS):
        body = client.track(since, symbols=chunk)
        statuses.update(_statuses(body, "symbols", chunk))
    tracked.record_symbols(statuses, since)
    logger.info(
        "Tracked %s on the market-data service from %s: %s",
        ", ".join(symbols),
        since.isoformat(),
        ", ".join(f"{s}: {st}" for s, st in statuses.items()),
    )
    return statuses


def read_tracking_untracked(
    client: ServiceClient,
    symbols: list[str],
    fetch: Callable[[list[str]], Mapping[str, tuple[str, Any]]],
    track_since: date,
    chunk_size: int,
    has_data: Callable[[Any], bool],
    what: str,
) -> dict[str, tuple[str, Any]]:
    """A read of stored data (bars, bounds, Splits) that tracks what it
    finds untracked, for the Bars and Splits service adapters.

    `fetch` reads a chunk of `symbols` (at most `chunk_size`) and returns
    each one's (status, answer); it raises its reader's own error. Symbols
    Tickbase reports `untracked` are forgotten from the tracked set, tracked
    from `track_since` (but not one Tickbase recently didn't know) and the
    `ready` ones read again, once. A Symbol left `pending` or `untracked`
    without data (`has_data`) is logged.

    Raises `ServiceUnavailableError` when tracking fails.
    """
    answered: dict[str, tuple[str, Any]] = {}
    for chunk in _chunks(symbols, chunk_size):
        answered.update(fetch(chunk))

    tracked = tracked_set(client)
    untracked = [s for s in symbols if answered[s][0] == UNTRACKED]
    tracked.forget_symbols(untracked)
    unknown = tracked.recently_unknown(untracked)
    to_track = [s for s in untracked if s not in unknown]
    if to_track:
        try:
            statuses = track_symbols(client, to_track, track_since)
        except ServiceUnavailableError as e:
            logger.warning("Tracking %s for a %s read failed: %s", ", ".join(to_track), what, e)
            raise
        retry = [s for s in to_track if statuses.get(s) == READY]
        for chunk in _chunks(retry, chunk_size):
            answered.update(fetch(chunk))

    missing = [s for s in symbols if answered[s][0] in (UNTRACKED, PENDING) and not has_data(answered[s][1])]
    if missing:
        logger.warning(
            "No %s yet for %s on the market-data service (%s)",
            what,
            ", ".join(missing),
            ", ".join(f"{s}: {answered[s][0]}" for s in missing),
        )
    return answered


class ServiceCoverage(Coverage):
    """Tracking on Tickbase, bound to a session for the facts refresh."""

    def __init__(self, client: ServiceClient, db: Session | None = None) -> None:
        self._client = client
        self._db = db
        self._tracked = tracked_set(client)

    def track(
        self, symbols: Sequence[str], currencies: Sequence[str], since: date
    ) -> CoverageReport:
        requested = list(dict.fromkeys(s.upper() for s in symbols))
        wanted = list(dict.fromkeys(currencies))
        skipped = self._tracked.symbols_covered(requested, since) | self._tracked.recently_unknown(requested)
        to_send = [s for s in requested if s not in skipped]
        covered = self._tracked.currencies_covered(wanted, since)
        currencies_to_send = [c for c in wanted if c not in covered]

        symbol_status: dict[str, TrackStatus] = {s: TrackStatus() for s in skipped}
        currency_status: dict[str, TrackStatus] = {c: TrackStatus() for c in wanted}
        known: list[str] = []
        unreached: set[str] = set()
        # Symbols and currencies go in separate requests, so a currency
        # Tickbase rejects can't fail the Symbols' tracking.
        for chunk in _chunks(to_send, MAX_TRACK_SYMBOLS):
            try:
                by_symbol = _statuses(self._client.track(since, symbols=chunk), "symbols", chunk)
            except ServiceUnavailableError as e:
                logger.warning("Tracking %d Symbol(s) on the market-data service failed: %s", len(chunk), e)
                throttled = isinstance(e, ServiceRateLimitedError)
                symbol_status.update({s: TrackStatus(error=str(e), throttled=throttled) for s in chunk})
                unreached.update(chunk)
                continue
            self._tracked.record_symbols(by_symbol, since)
            for symbol, status in by_symbol.items():
                symbol_status[symbol] = TrackStatus(error=QUEUED_REASON) if status == QUEUED else TrackStatus()
                if status != NOT_FOUND:
                    known.append(symbol)
            queued = [s for s, st in by_symbol.items() if st == QUEUED]
            if queued:
                logger.info("Market-data service queued %s: their history loads in the background", queued)
        for chunk in _chunks(currencies_to_send, MAX_TRACK_CURRENCIES):
            try:
                by_currency = _statuses(self._client.track(since, currencies=chunk), "currencies", chunk)
            except ServiceUnavailableError as e:
                logger.warning("Tracking FX for %s on the market-data service failed: %s", chunk, e)
                throttled = isinstance(e, ServiceRateLimitedError)
                currency_status.update({c: TrackStatus(error=str(e), throttled=throttled) for c in chunk})
                continue
            self._tracked.record_currencies(by_currency, since)

        own = self._currencies_of(requested, self._refresh_facts(known))
        for currency in sorted({c for c in own.values() if c}):
            if currency in currency_status:
                continue
            reached = [s for s, c in own.items() if c == currency and s not in unreached]
            currency_status[currency] = (
                TrackStatus()
                if reached
                else TrackStatus(error=next(symbol_status[s].error for s, c in own.items() if c == currency))
            )
        return CoverageReport(
            symbols={s: symbol_status[s] for s in requested},
            currencies=currency_status,
        )

    def _refresh_facts(self, symbols: list[str]) -> dict[str, InstrumentFacts]:
        """Tickbase's facts of `symbols`, copied into their `tickers` rows
        (ADR 0004). Best effort: tracking already happened, so a failed read
        leaves the copy as it was (and is logged)."""
        facts: dict[str, InstrumentFacts] = {}
        for chunk in _chunks(symbols, MAX_FACTS_SYMBOLS):
            try:
                body = self._client.get_instruments(chunk)
                answered = body.get("instruments") or {}
                facts.update(
                    {s: facts_from_answer(s, answered[s]) for s in chunk if isinstance(answered.get(s), dict)}
                )
            except (ServiceUnavailableError, AttributeError) as e:
                logger.warning("Facts of tracked %s unavailable; their copy is left as it was: %s", chunk, e)
        if facts and self._db is not None:
            # Imported here: the ticker service imports the market-data port,
            # which imports this module.
            from asistrader.services import ticker_service

            ticker_service.refresh_instruments(self._db, facts.values())
        return facts

    def _currencies_of(
        self, symbols: list[str], facts: Mapping[str, InstrumentFacts]
    ) -> dict[str, str | None]:
        """Each Symbol's currency: from the facts just read, else from its
        `tickers` row."""
        currency: dict[str, str | None] = {s: f.currency for s, f in facts.items() if s in symbols}
        missing = [s for s in symbols if not currency.get(s)]
        if missing and self._db is not None:
            from asistrader.models.db import Ticker

            rows = self._db.query(Ticker.symbol, Ticker.currency).filter(Ticker.symbol.in_(missing))
            currency.update({symbol: ccy for symbol, ccy in rows})
        return currency


def _statuses(body: Mapping[str, Any], kind: str, keys: Sequence[str]) -> dict[str, str]:
    """Each key's status in a `track` answer. An answer missing one, or one
    that can't be read, is the service failing: it answers for every key."""
    try:
        answered = body[kind] if keys else {}
        return {k: str(answered[k]["status"]) for k in keys}
    except (KeyError, TypeError) as e:
        raise ServiceUnavailableError(
            f"market-data service sent a track answer that can't be read ({kind}: {e!r})"
        ) from e


def _chunks(items: list[str], size: int) -> Iterator[list[str]]:
    for i in range(0, len(items), size):
        yield items[i : i + size]
