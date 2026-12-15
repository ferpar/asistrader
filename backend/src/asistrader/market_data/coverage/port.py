"""The Coverage port: the value types every adapter returns and the interface
every adapter implements.

Adapters subclass `Coverage` explicitly, so the type checker verifies each one
where it is defined.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Protocol


@dataclass(frozen=True)
class TrackStatus:
    """What tracking did for one Symbol or currency.

    `stored` is how many daily bars (or FX rates) this call newly stored: 0
    when the data was already there, or when the adapter doesn't store data
    itself. `error` says why the Symbol or currency couldn't be brought up to
    date (e.g. the source was unreachable); None when it was.

    `throttled` says the source refused because it is rate-limiting this
    client (e.g. Yahoo's "Too Many Requests", an HTTP 429): an error that
    isn't about this Symbol or currency and goes away by waiting, so a
    caller tracking many should back off rather than carry on. A throttled
    status always has an `error` too.
    """

    stored: int = 0
    error: str | None = None
    throttled: bool = False

    @property
    def ok(self) -> bool:
        return self.error is None


@dataclass(frozen=True)
class CoverageReport:
    """The outcome of one `track` call.

    `symbols` has every requested Symbol, keyed upper-cased, in request
    order. `currencies` has every requested currency (codes kept as given,
    'GBp' is not 'GBP') followed by those of the tracked Symbols, each once.
    USD, the FX anchor, never needs rates: it is always there with nothing
    stored.
    """

    symbols: Mapping[str, TrackStatus] = field(default_factory=dict)
    currencies: Mapping[str, TrackStatus] = field(default_factory=dict)

    @property
    def errors(self) -> dict[str, str]:
        """Every Symbol and currency that failed, with its reason."""
        return {
            key: status.error
            for key, status in (*self.symbols.items(), *self.currencies.items())
            if status.error is not None
        }

    @property
    def throttled(self) -> bool:
        """Whether the source throttled any Symbol or currency."""
        return any(s.throttled for s in (*self.symbols.values(), *self.currencies.values()))


class Coverage(Protocol):
    """The Coverage capability of the market-data port: which data exists.

    Reads (Bars, Splits, FX) only serve stored data; tracking is how data
    comes to be stored and kept fresh (ADR 0004, ADR 0005).
    """

    def track(
        self, symbols: Sequence[str], currencies: Sequence[str], since: date
    ) -> CoverageReport:
        """Make sure the daily bars and Splits of every Symbol, and the FX
        rates of every currency and of each Symbol's currency, exist from
        `since` onwards, and keep them fresh.

        Returns once the data is readable: tracking an unknown Symbol loads
        its history and its facts before returning, so it shows straight
        away. Tracking again with an earlier `since` extends the history
        backwards; tracking data that is already there stores nothing.

        Symbols are matched case-insensitively; an index Instrument (a
        benchmark) is just another Symbol. A Symbol or currency the source
        can't bring up to date is reported in its `TrackStatus`, never raised,
        and doesn't stop the others. Once the source throttles, though, an
        adapter may report the rest throttled without trying them. A Symbol
        the source doesn't know is tracked with nothing stored.
        """
        ...
