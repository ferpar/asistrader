"""Builds each capability's adapter from `MarketDataConfig`, once, at startup.

A capability's adapter is reached through a *factory* that binds it to the
caller's DB session (or None). Adapters that read AsisTrader's own tables, or
that must hand the request's connection back before a network call, need that
session; the rest ignore it.

To add a capability: give it a `<capability>/` package (a `port` module,
re-exported from its `__init__`, and adapters that subclass the port), a field
on `MarketDataConfig`, an `<CAPABILITY>_ADAPTERS` registry and a field on
`Wiring` below, and an accessor in `asistrader.market_data`.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import TypeVar

from sqlalchemy.orm import Session

from asistrader.market_data.config import MarketDataConfig, env_var
from asistrader.market_data.fx import Fx
from asistrader.market_data.fx.fake import FakeFx
from asistrader.market_data.fx.yahoo import YahooFx
from asistrader.market_data.instruments import Instruments
from asistrader.market_data.instruments.fake import FakeInstruments
from asistrader.market_data.instruments.yahoo import YahooInstruments
from asistrader.market_data.quotes import Quotes
from asistrader.market_data.quotes.fake import FakeQuotes
from asistrader.market_data.quotes.yahoo import YahooQuotes

T = TypeVar("T")
Factory = Callable[[Session | None], T]


def shared(adapter: T) -> Factory[T]:
    """A factory that hands out one adapter instance regardless of session —
    for in-memory adapters, whose state must outlive a request."""
    return lambda _db: adapter


# Each registry maps an adapter name to a builder, called once at startup,
# that returns the capability's factory.
QUOTES_ADAPTERS: Mapping[str, Callable[[], Factory[Quotes]]] = {
    "yahoo": lambda: YahooQuotes,
    "fake": lambda: shared(FakeQuotes()),
}

INSTRUMENTS_ADAPTERS: Mapping[str, Callable[[], Factory[Instruments]]] = {
    "yahoo": lambda: shared(YahooInstruments()),
    "fake": lambda: shared(FakeInstruments()),
}

FX_ADAPTERS: Mapping[str, Callable[[], Factory[Fx]]] = {
    "yahoo": lambda: YahooFx,
    "fake": lambda: shared(FakeFx()),
}


class UnknownAdapterError(ValueError):
    """A capability was configured with an adapter that doesn't exist."""


@dataclass(frozen=True)
class Wiring:
    """The adapter factory chosen for each capability."""

    quotes: Factory[Quotes]
    instruments: Factory[Instruments]
    fx: Factory[Fx]


def _pick(capability: str, registry: Mapping[str, Callable[[], Factory[T]]], name: str) -> Factory[T]:
    try:
        return registry[name]()
    except KeyError:
        raise UnknownAdapterError(
            f"{env_var(capability)}={name!r}: expected one of {sorted(registry)}"
        ) from None


def build_wiring(config: MarketDataConfig) -> Wiring:
    return Wiring(
        quotes=_pick("quotes", QUOTES_ADAPTERS, config.quotes),
        instruments=_pick("instruments", INSTRUMENTS_ADAPTERS, config.instruments),
        fx=_pick("fx", FX_ADAPTERS, config.fx),
    )


# Read at startup (first import, when the app loads its services). A bad
# config fails the app's start rather than its first request.
_wiring = build_wiring(MarketDataConfig.from_env())


def current() -> Wiring:
    return _wiring


def install(wiring: Wiring) -> Wiring:
    """Replace the wiring, returning the previous one. For tests."""
    global _wiring
    previous, _wiring = _wiring, wiring
    return previous
