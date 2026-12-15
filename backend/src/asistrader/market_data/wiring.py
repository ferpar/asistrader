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

from asistrader.market_data.bars import Bars
from asistrader.market_data.bars.fake import FakeBars
from asistrader.market_data.bars.service import ServiceBars
from asistrader.market_data.bars.yahoo import YahooBars
from asistrader.market_data.config import MarketDataConfig, env_var
from asistrader.market_data.coverage import Coverage
from asistrader.market_data.coverage.fake import FakeCoverage
from asistrader.market_data.coverage.service import ServiceCoverage
from asistrader.market_data.coverage.yahoo import YahooCoverage
from asistrader.market_data.fx import Fx
from asistrader.market_data.fx.fake import FakeFx
from asistrader.market_data.fx.service import ServiceFx
from asistrader.market_data.fx.yahoo import YahooFx
from asistrader.market_data.instruments import Instruments
from asistrader.market_data.instruments.fake import FakeInstruments
from asistrader.market_data.instruments.service import ServiceInstruments
from asistrader.market_data.instruments.yahoo import YahooInstruments
from asistrader.market_data.quotes import Quotes
from asistrader.market_data.quotes.fake import FakeQuotes
from asistrader.market_data.quotes.service import ServiceQuotes
from asistrader.market_data.quotes.yahoo import YahooQuotes
from asistrader.market_data.service_client import ServiceNotConfiguredError, shared_client
from asistrader.market_data.splits import Splits
from asistrader.market_data.splits.fake import FakeSplits
from asistrader.market_data.splits.service import ServiceSplits
from asistrader.market_data.splits.yahoo import YahooSplits

T = TypeVar("T")
Factory = Callable[[Session | None], T]


def shared(adapter: T) -> Factory[T]:
    """A factory that hands out one adapter instance regardless of session —
    for in-memory adapters, whose state must outlive a request."""
    return lambda _db: adapter


def _bound_to_session(adapter: Callable[..., T], client: object) -> Factory[T]:
    """A factory that builds the adapter per session around one shared
    client — for service adapters that also write AsisTrader's tables (the
    service Coverage refreshes the `tickers` copy of Instrument facts)."""
    return lambda db: adapter(client, db)


# Each registry maps an adapter name to a builder, called once at startup,
# that returns the capability's factory.
QUOTES_ADAPTERS: Mapping[str, Callable[[], Factory[Quotes]]] = {
    "yahoo": lambda: YahooQuotes,
    "fake": lambda: shared(FakeQuotes()),
    "service": lambda: shared(ServiceQuotes(shared_client())),
}

INSTRUMENTS_ADAPTERS: Mapping[str, Callable[[], Factory[Instruments]]] = {
    "yahoo": lambda: shared(YahooInstruments()),
    "fake": lambda: shared(FakeInstruments()),
    "service": lambda: shared(ServiceInstruments(shared_client())),
}

FX_ADAPTERS: Mapping[str, Callable[[], Factory[Fx]]] = {
    "yahoo": lambda: YahooFx,
    "fake": lambda: shared(FakeFx()),
    "service": lambda: shared(ServiceFx(shared_client())),
}

BARS_ADAPTERS: Mapping[str, Callable[[], Factory[Bars]]] = {
    "yahoo": lambda: YahooBars,
    "fake": lambda: shared(FakeBars()),
    "service": lambda: shared(ServiceBars(shared_client())),
}

SPLITS_ADAPTERS: Mapping[str, Callable[[], Factory[Splits]]] = {
    "yahoo": lambda: YahooSplits,
    "fake": lambda: shared(FakeSplits()),
    "service": lambda: shared(ServiceSplits(shared_client())),
}

COVERAGE_ADAPTERS: Mapping[str, Callable[[], Factory[Coverage]]] = {
    "yahoo": lambda: YahooCoverage,
    "fake": lambda: shared(FakeCoverage()),
    "service": lambda: _bound_to_session(ServiceCoverage, shared_client()),
}


class UnknownAdapterError(ValueError):
    """A capability was configured with an adapter that doesn't exist."""


@dataclass(frozen=True)
class Wiring:
    """The adapter factory chosen for each capability."""

    quotes: Factory[Quotes]
    instruments: Factory[Instruments]
    fx: Factory[Fx]
    bars: Factory[Bars]
    splits: Factory[Splits]
    coverage: Factory[Coverage]


def _pick(capability: str, registry: Mapping[str, Callable[[], Factory[T]]], name: str) -> Factory[T]:
    try:
        return registry[name]()
    except KeyError:
        raise UnknownAdapterError(
            f"{env_var(capability)}={name!r}: expected one of {sorted(registry)}"
        ) from None
    except ServiceNotConfiguredError as e:
        raise ServiceNotConfiguredError(f"{env_var(capability)}={name!r}: {e}") from None


def build_wiring(config: MarketDataConfig) -> Wiring:
    """Each capability's adapter factory. Raises `UnknownAdapterError`,
    `ServiceNotConfiguredError` or `config.MismatchedAdaptersError` for a
    config the app can't start with."""
    wiring = Wiring(
        quotes=_pick("quotes", QUOTES_ADAPTERS, config.quotes),
        instruments=_pick("instruments", INSTRUMENTS_ADAPTERS, config.instruments),
        fx=_pick("fx", FX_ADAPTERS, config.fx),
        bars=_pick("bars", BARS_ADAPTERS, config.bars),
        splits=_pick("splits", SPLITS_ADAPTERS, config.splits),
        coverage=_pick("coverage", COVERAGE_ADAPTERS, config.coverage),
    )
    config.check()
    return wiring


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
