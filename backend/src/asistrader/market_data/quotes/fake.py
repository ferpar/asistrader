"""In-memory Quotes adapter, for tests (and offline runs)."""

from collections.abc import Sequence

from asistrader.market_data.quotes.port import Quote, QuoteBatch, Quotes


class FakeQuotes(Quotes):
    """Quotes from an in-memory table. Starts empty: every symbol is unpriced
    until `set_quote` gives it a price. Setting `available = False` simulates
    an outage, which prices nothing."""

    def __init__(self) -> None:
        self._quotes: dict[str, Quote] = {}
        self.available = True

    def set_quote(self, symbol: str, price: float, currency: str | None = "USD") -> None:
        sym = symbol.upper()
        self._quotes[sym] = Quote(sym, float(price), currency)

    def get_quote(self, symbol: str) -> Quote | None:
        if not self.available:
            return None
        return self._quotes.get(symbol.upper())

    def get_quotes(self, symbols: Sequence[str]) -> QuoteBatch:
        requested = list(dict.fromkeys(s.upper() for s in symbols))
        priced = {s: q for s in requested if (q := self.get_quote(s)) is not None}
        return QuoteBatch(
            quotes=priced,
            unpriced=tuple(s for s in requested if s not in priced),
        )
