"""Quotes: the latest price of any Symbol, live.

Unlike stored data (Bars, Splits, FX), a Quote is available for any symbol,
tracked or not, and is never stored as a bar (ADR 0004).

Adapters:
  * `yahoo.YahooQuotes` — yfinance, with a 60 s process-local cache.
  * `fake.FakeQuotes`   — in-memory, for tests.

Every adapter must pass `tests/test_market_data/test_quotes_contract.py`.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class Quote:
    """The latest price of a Symbol, in the currency it trades in.

    `currency` is None when the source couldn't say.
    """

    symbol: str
    price: float
    currency: str | None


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
        """The live Quote for one symbol, or None if it can't be priced."""
        ...

    def get_quotes(self, symbols: Sequence[str]) -> QuoteBatch:
        """Quotes for many symbols at once (live P&L, the radar, IRR)."""
        ...
