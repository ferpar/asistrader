"""The Quotes port: the value types every adapter returns and the interface
every adapter implements.

Adapters subclass `Quotes` explicitly, so the type checker verifies each one
where it is defined.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol


@dataclass(frozen=True)
class Quote:
    """The latest price of a Symbol, in the currency it trades in, and when
    it was taken (GLOSSARY: Quote).

    `currency` is None when the source couldn't say. `as_of` is the moment
    the price was taken, timezone-aware in UTC: Tickbase's time for a stored
    Quote, the fetch time for a live one. It is None only when the source
    didn't say, which a caller shows as an unknown time, never as "now".
    """

    symbol: str
    price: float
    currency: str | None
    as_of: datetime | None


@dataclass(frozen=True)
class QuoteBatch:
    """The answer to a request for several Quotes.

    Every requested symbol (upper-cased) is in exactly one of `quotes` or
    `unpriced`: a symbol the source couldn't price is reported, never raised.
    """

    quotes: Mapping[str, Quote] = field(default_factory=dict)
    unpriced: tuple[str, ...] = ()

    def get(self, symbol: str) -> Quote | None:
        return self.quotes.get(symbol.upper())


class Quotes(Protocol):
    """The Quotes capability of the market-data port.

    Symbols are matched case-insensitively and reported upper-cased. A symbol
    that can't be priced (unknown, delisted, or the source is down) is a
    `None` / `unpriced` answer, never an exception.
    """

    def get_quote(self, symbol: str) -> Quote | None:
        """The latest Quote for one symbol, or None if it can't be priced."""
        ...

    def get_quotes(self, symbols: Sequence[str]) -> QuoteBatch:
        """Quotes for many symbols at once (live P&L, the radar, IRR)."""
        ...
