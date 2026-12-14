"""In-memory FX adapter, for tests (and offline runs)."""

from collections import defaultdict
from collections.abc import Sequence
from datetime import date

from asistrader.market_data.fx.port import Fx, FxRate, FxRateTable, pairs_for


class FakeFx(Fx):
    """FX rates from an in-memory table. Starts empty: every currency but USD
    is unavailable until `set_rate` gives it a rate. `calls` records each
    `rate_table` request, so a test can check how often the port was asked."""

    def __init__(self) -> None:
        self._rates: dict[str, dict[date, FxRate]] = defaultdict(dict)
        self.calls: list[tuple[tuple[str, ...], date, date]] = []

    def set_rate(self, currency: str, day: date, rate_to_usd: float) -> None:
        self._rates[currency][day] = FxRate(currency, day, float(rate_to_usd))

    def rate_table(
        self, currencies: Sequence[str], start: date, end: date
    ) -> FxRateTable:
        self.calls.append((tuple(currencies), start, end))
        return FxRateTable.select(
            start,
            end,
            {c: self._rates[c].values() for c in pairs_for(currencies) if c in self._rates},
        )
