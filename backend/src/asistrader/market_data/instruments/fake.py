"""In-memory Instruments adapter, for tests (and offline runs)."""

from asistrader.market_data.instruments.port import (
    STOCK,
    InstrumentFacts,
    InstrumentMatch,
    Instruments,
    InstrumentsUnavailableError,
)

SEARCH_RESULTS = 10


class FakeInstruments(Instruments):
    """Instruments from an in-memory table. Starts empty: every Symbol is
    unknown until `add` describes it.

    Search matches the query against each Instrument's symbol and name,
    case-insensitively, in the order they were added. Setting
    `available = False` simulates an outage; `fail` makes one Symbol's facts
    unreachable. `lookups` records every Symbol asked for facts.
    """

    def __init__(self) -> None:
        self._instruments: dict[str, tuple[InstrumentFacts, str | None]] = {}
        self._failures: dict[str, str] = {}
        self.available = True
        self.lookups: list[str] = []

    def add(
        self,
        symbol: str,
        name: str | None = None,
        currency: str | None = "USD",
        instrument_type: str | None = STOCK,
        listing_country: str | None = None,
        price_hint: int | None = 2,
        exchange: str | None = None,
        tradingview_code: str | None = None,
        isin: str | None = None,
        description: str | None = None,
    ) -> InstrumentFacts:
        facts = InstrumentFacts(
            symbol=symbol.upper(),
            name=name,
            currency=currency,
            instrument_type=instrument_type,
            listing_country=listing_country,
            price_hint=price_hint,
            tradingview_code=tradingview_code,
            isin=isin,
            description=description,
        )
        self._instruments[facts.symbol] = (facts, exchange)
        return facts

    def fail(self, symbol: str, reason: str = "source unavailable") -> None:
        """Make facts lookups of `symbol` raise, as an outage would."""
        self._failures[symbol.upper()] = reason

    def search(self, query: str, instrument_type: str | None = None) -> list[InstrumentMatch]:
        needle = query.strip().lower()
        if not needle or not self.available:
            return []
        return [
            InstrumentMatch(f.symbol, f.name, exchange, f.instrument_type)
            for f, exchange in self._instruments.values()
            if (needle in f.symbol.lower() or needle in (f.name or "").lower())
            and (instrument_type is None or f.instrument_type == instrument_type)
        ][:SEARCH_RESULTS]

    def get_facts(self, symbol: str) -> InstrumentFacts | None:
        sym = symbol.upper()
        self.lookups.append(sym)
        if not self.available:
            raise InstrumentsUnavailableError("source unavailable")
        if sym in self._failures:
            raise InstrumentsUnavailableError(self._failures[sym])
        entry = self._instruments.get(sym)
        return entry[0] if entry else None
