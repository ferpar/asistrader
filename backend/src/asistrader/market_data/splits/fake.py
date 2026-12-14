"""In-memory Splits adapter, for tests (and offline runs)."""

from collections.abc import Sequence
from datetime import date
from decimal import Decimal

from asistrader.market_data.splits.port import Split, Splits


class FakeSplits(Splits):
    """Splits from an in-memory table. Starts empty: no symbol has split
    until `add_split` records one."""

    def __init__(self) -> None:
        self._splits: dict[str, dict[date, Split]] = {}

    def add_split(self, symbol: str, day: date, ratio: Decimal | float | str) -> None:
        self._splits.setdefault(symbol.upper(), {})[day] = Split(day, Decimal(str(ratio)))

    def get_splits(self, symbols: Sequence[str]) -> dict[str, tuple[Split, ...]]:
        return {
            sym: tuple(split for _, split in sorted(self._splits.get(sym, {}).items()))
            for sym in dict.fromkeys(s.upper() for s in symbols)
        }
