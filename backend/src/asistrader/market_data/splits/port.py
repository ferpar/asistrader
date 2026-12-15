"""The Splits port: the value types every adapter returns and the interface
every adapter implements.

Adapters subclass `Splits` explicitly, so the type checker verifies each one
where it is defined.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Protocol


class SplitsUnavailableError(Exception):
    """The Splits source can't be asked right now (the market-data service is
    down or answered wrongly). Not a Symbol without Splits: a Portfolio
    replay fails on its own rather than missing a split."""


@dataclass(frozen=True)
class Split:
    """A split event of an instrument: `ratio` new units per old unit (2 for a
    2-for-1 split, 0.1 for a 1-for-10 reverse split), effective from `date`.

    Stored closes are already split-adjusted (ADR 0002), so a Portfolio
    applies these to express Lots bought before a split in the same basis.
    """

    date: date
    ratio: Decimal


class Splits(Protocol):
    """The Splits capability of the market-data port.

    Symbols are matched case-insensitively and the answer is keyed by the
    upper-cased Symbol. Every requested Symbol is in it, with its Splits in
    date order; a Symbol without any (an index Instrument, or no data at all)
    maps to an empty tuple, never an error. Raises `SplitsUnavailableError`
    when the source can't be asked.
    """

    def get_splits(self, symbols: Sequence[str]) -> Mapping[str, tuple[Split, ...]]:
        """Split events of many Symbols at once (Portfolio replay)."""
        ...
