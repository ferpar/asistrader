"""The Bars port: the value types every adapter returns and the interface
every adapter implements.

Adapters subclass `Bars` explicitly, so the type checker verifies each one
where it is defined.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Protocol


class BarsUnavailableError(Exception):
    """The Bars source can't be asked right now (the market-data service is
    down or answered wrongly). Not a Symbol without data: a feature that
    reads bars fails on its own, saying market data is unavailable, rather
    than measuring, valuing or detecting on missing bars."""


@dataclass(frozen=True)
class Bar:
    """One stored daily session of a Symbol (finished sessions only, ADR 0004).

    `close` is the raw close: split-adjusted but not dividend-adjusted, like
    open/high/low (ADR 0002). `adj_close` is the split- and dividend-adjusted
    close, for measurement only; None where the source hasn't filled it. Any
    other field is None where the source has no value.
    """

    date: date
    open: float | None
    high: float | None
    low: float | None
    close: float | None
    adj_close: float | None
    volume: float | None


@dataclass(frozen=True)
class CloseSeries:
    """A Symbol's daily closes as parallel columns, in date order.

    A day is in the series when it has a raw close: `close[i]` is the raw
    close on `dates[i]` and `adj_close[i]` the adjusted close, or None where
    it hasn't been filled. Use `raw()` for real prices (Portfolio Value) and
    `adjusted()` for measurement (Basket Indexes, the Momentum Score, Clean
    Momentum), never a mix (ADR 0002).
    """

    dates: tuple[date, ...] = ()
    close: tuple[float, ...] = ()
    adj_close: tuple[float | None, ...] = ()

    def raw(self) -> list[tuple[date, float]]:
        """(date, raw close) pairs."""
        return list(zip(self.dates, self.close))

    def adjusted(self) -> list[tuple[date, float]]:
        """(date, adjusted close) pairs, skipping days without one."""
        return [(d, a) for d, a in zip(self.dates, self.adj_close) if a is not None]


@dataclass(frozen=True)
class DateBounds:
    """The first and last stored day of a Symbol; both None without data."""

    earliest: date | None = None
    latest: date | None = None


class Bars(Protocol):
    """The Bars capability of the market-data port: stored daily bars.

    Every read takes any number of Symbols and answers them in one call.
    Symbols are matched case-insensitively and the answer is keyed by the
    upper-cased Symbol; every requested Symbol is in it, a Symbol without
    data mapping to an empty answer, never an error. Date ranges are
    inclusive at both ends; None leaves that end open.

    An index Instrument (e.g. a benchmark such as ^GSPC) is just another
    Symbol. It has no splits or dividends, so its adjusted close is its close.

    Raises `BarsUnavailableError` when the source can't be asked.
    """

    def get_closes(
        self,
        symbols: Sequence[str],
        start: date | None = None,
        end: date | None = None,
    ) -> Mapping[str, CloseSeries]:
        """Raw and adjusted closes per Symbol (the radar, Basket Indexes,
        Portfolio valuation)."""
        ...

    def get_bars(
        self,
        symbols: Sequence[str],
        start: date | None = None,
        end: date | None = None,
    ) -> Mapping[str, Sequence[Bar]]:
        """Full daily bars per Symbol, in date order (the read endpoints, the
        strategy draft, SL/TP detection)."""
        ...

    def get_bars_before(
        self, symbols: Sequence[str], day: date
    ) -> Mapping[str, Bar | None]:
        """Each Symbol's last stored bar strictly before `day`, however far
        back, or None when it has none. A bar counts even when some of its
        values are missing. SL/TP detection seeds its scan with this bar's
        close, the session before the scan's first day."""
        ...

    def get_bounds(self, symbols: Sequence[str]) -> Mapping[str, DateBounds]:
        """The stored date bounds per Symbol."""
        ...
