"""The eligible universe: the instruments a Simulation on a given day may use.

The Radar needs about `MIN_BARS` sessions of history before the Simulation
Date to draw an instrument's card, so a Simulation on `day` may only use the
instruments with at least that many daily bars (days with a close) strictly
before it. Later listings drop out on their own until they have enough. The
candidates are today's instruments, so the universe is today's survivors:
accepted, since the Reveal's baselines run on the same set (GLOSSARY.md,
Simulation).

Market data is read only through the Bars port, which the caller passes in
(`market_data.bars(db)`); the candidate Symbols are plain input.

  * `eligible_universe(bars, symbols, day)` is what a Simulation uses: it
    reads no bar on or after `day`.
  * `Eligibility.read(bars, symbols)` reads each Symbol's whole history once
    and answers for any day (`on`, `count_on`) and the earliest day with
    enough of the universe (`earliest_with`, `earliest_with_share`): for
    reports, never for a Player.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta

from asistrader.market_data.bars import Bars

MIN_BARS = 400

_ONE_DAY = timedelta(days=1)


def _symbols(symbols: Sequence[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(s.upper() for s in symbols))


def eligible_universe(
    bars: Bars, symbols: Sequence[str], day: date, min_bars: int = MIN_BARS
) -> tuple[str, ...]:
    """The `symbols` (upper-cased, in the order given) with at least
    `min_bars` daily closes strictly before `day`. Reads nothing on or after
    `day`."""
    wanted = _symbols(symbols)
    if not wanted:
        return ()
    closes = bars.get_closes(wanted, end=day - _ONE_DAY)
    return tuple(s for s in wanted if len(closes[s].dates) >= min_bars)


@dataclass(frozen=True)
class Eligibility:
    """From which day each Symbol is eligible: the day after its
    `min_bars`th close, or None when it has fewer than that."""

    symbols: tuple[str, ...]
    eligible_from: Mapping[str, date | None] = field(default_factory=dict)
    min_bars: int = MIN_BARS

    @classmethod
    def read(cls, bars: Bars, symbols: Sequence[str], min_bars: int = MIN_BARS) -> Eligibility:
        """Each Symbol's eligibility, from its whole stored history."""
        wanted = _symbols(symbols)
        closes = bars.get_closes(wanted) if wanted else {}
        eligible_from: dict[str, date | None] = {}
        for symbol in wanted:
            dates = closes[symbol].dates
            eligible_from[symbol] = dates[min_bars - 1] + _ONE_DAY if len(dates) >= min_bars else None
        return cls(symbols=wanted, eligible_from=eligible_from, min_bars=min_bars)

    def on(self, day: date) -> tuple[str, ...]:
        """The eligible universe on `day` (as `eligible_universe` answers)."""
        return tuple(s for s in self.symbols if (since := self.eligible_from[s]) is not None and since <= day)

    def count_on(self, day: date) -> int:
        return len(self.on(day))

    def earliest_with(self, count: int) -> date | None:
        """The first day on which at least `count` Symbols are eligible, or
        None when fewer than `count` ever are."""
        if count < 1:
            raise ValueError("count must be at least 1")
        days = sorted(d for d in self.eligible_from.values() if d is not None)
        return days[count - 1] if len(days) >= count else None

    def earliest_with_share(self, share: float) -> date | None:
        """The first day on which at least `share` (0 to 1) of the Symbols
        are eligible, or None when that share never is."""
        return self.earliest_with(self.count_for_share(share))

    def count_for_share(self, share: float) -> int:
        """How many Symbols make `share` of them: at least 1."""
        # A hair under, so 0.7 of 10 is 7, not 8.
        return max(1, math.ceil(share * len(self.symbols) - 1e-9))
