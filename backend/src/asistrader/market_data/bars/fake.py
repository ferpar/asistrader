"""In-memory Bars adapter, for tests (and offline runs)."""

from collections.abc import Iterable, Sequence
from datetime import date

from asistrader.market_data.bars.port import Bar, Bars, CloseSeries, DateBounds


class FakeBars(Bars):
    """Bars from an in-memory table. Starts empty: every symbol has no data
    until `add_bars` gives it some."""

    def __init__(self) -> None:
        self._bars: dict[str, dict[date, Bar]] = {}

    def add_bars(self, symbol: str, bars: Iterable[Bar]) -> None:
        """Store `bars` for `symbol`, replacing any on the same days."""
        stored = self._bars.setdefault(symbol.upper(), {})
        for bar in bars:
            stored[bar.date] = bar

    def _in_range(self, symbol: str, start: date | None, end: date | None) -> list[Bar]:
        return [
            bar
            for day, bar in sorted(self._bars.get(symbol, {}).items())
            if (start is None or day >= start) and (end is None or day <= end)
        ]

    def get_closes(
        self,
        symbols: Sequence[str],
        start: date | None = None,
        end: date | None = None,
    ) -> dict[str, CloseSeries]:
        out: dict[str, CloseSeries] = {}
        for sym in dict.fromkeys(s.upper() for s in symbols):
            bars = [b for b in self._in_range(sym, start, end) if b.close is not None]
            out[sym] = CloseSeries(
                dates=tuple(b.date for b in bars),
                close=tuple(b.close for b in bars),  # type: ignore[misc]
                adj_close=tuple(b.adj_close for b in bars),
            )
        return out

    def get_bars(
        self,
        symbols: Sequence[str],
        start: date | None = None,
        end: date | None = None,
    ) -> dict[str, list[Bar]]:
        return {
            sym: self._in_range(sym, start, end)
            for sym in dict.fromkeys(s.upper() for s in symbols)
        }

    def get_bars_before(self, symbols: Sequence[str], day: date) -> dict[str, Bar | None]:
        out: dict[str, Bar | None] = {}
        for sym in dict.fromkeys(s.upper() for s in symbols):
            earlier = [d for d in self._bars.get(sym, {}) if d < day]
            out[sym] = self._bars[sym][max(earlier)] if earlier else None
        return out

    def get_bounds(self, symbols: Sequence[str]) -> dict[str, DateBounds]:
        out: dict[str, DateBounds] = {}
        for sym in dict.fromkeys(s.upper() for s in symbols):
            days = self._bars.get(sym, {})
            out[sym] = DateBounds(min(days), max(days)) if days else DateBounds()
        return out
