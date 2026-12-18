"""The Instruments port: the value types every adapter returns and the
interface every adapter implements.

Adapters subclass `Instruments` explicitly, so the type checker verifies each
one where it is defined.
"""

from dataclasses import dataclass
from typing import Protocol

# Instrument types every adapter reports in AsisTrader's vocabulary. Other
# kinds keep the source's own name, lower-cased ("mutualfund", "future"...).
STOCK = "stock"
ETF = "etf"
INDEX = "index"


@dataclass(frozen=True)
class InstrumentFacts:
    """What the market says an Instrument is.

    `instrument_type` is "stock", "etf", "index" or another lower-cased kind.
    `listing_country` is the ISO-2 country of the venue the Symbol is listed
    on, not the company's domicile. `price_hint` is how many decimals its
    prices are shown with. `tradingview_code` is the listing's TradingView
    Code (`EXCHANGE:SYMBOL`, e.g. `BME:SAN`), `isin` the security's ISIN and
    `description` what the business does, in the source's words (GLOSSARY.md).
    Any fact is None when the source doesn't say.
    """

    symbol: str
    name: str | None = None
    currency: str | None = None
    instrument_type: str | None = None
    listing_country: str | None = None
    price_hint: int | None = None
    tradingview_code: str | None = None
    isin: str | None = None
    description: str | None = None


@dataclass(frozen=True)
class InstrumentMatch:
    """One Instrument found by a search, as the source names it."""

    symbol: str
    name: str | None = None
    exchange: str | None = None
    instrument_type: str | None = None


class InstrumentsUnavailableError(Exception):
    """The source couldn't be asked (outage, network error). Distinct from an
    unknown Symbol, which is a `None` answer."""


class Instruments(Protocol):
    """The Instruments capability of the market-data port: symbol search and
    instrument facts, live for any Symbol, tracked or not.
    """

    def search(self, query: str, instrument_type: str | None = None) -> list[InstrumentMatch]:
        """Instruments matching `query` (a Symbol or a name), best first, at
        most ten. With `instrument_type`, only Instruments of that type.

        A blank query, no match or an unreachable source is an empty list,
        never an exception.
        """
        ...

    def get_facts(self, symbol: str) -> InstrumentFacts | None:
        """The facts of one Symbol, or None if the source doesn't know it.

        Symbols are matched case-insensitively and reported upper-cased.
        Raises `InstrumentsUnavailableError` when the source can't be asked,
        so callers can tell an unknown Symbol from an outage.
        """
        ...
