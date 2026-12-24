"""The eligible universe: the instruments a Simulation on a given day may use.

A Simulation Date is what was known at that day's close, and the Radar draws
an instrument's card from the closes in its window: the `WINDOW_DAYS`
calendar days ending on that day, its own close included (the live Radar's
indicator window, the same the engine's cards use). The 1-year Momentum
needs `MIN_CLOSES` of them. So an instrument is eligible on `day` when it has
at least `MIN_CLOSES` daily closes in [`day` - `WINDOW_DAYS`, `day`]. Later
listings drop out on their own until they have enough, and so does an
instrument whose closes stop.

The candidates are today's instruments, so the universe is today's
survivors. That is accepted (issue #149, ADR 0011): the Reveal's baselines
run on the same set.

Market data is read only through the Bars port, which the caller passes in
(`market_data.bars(db)`); the candidate Symbols are plain input.

  * `eligible_universe(bars, symbols, day)` is what a Simulation uses: it
    reads nothing after `day`.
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
from asistrader.simulation.engine.cards import CARD_WINDOW_DAYS

# The Radar's indicator window, in calendar days ending on the day: a card's own.
WINDOW_DAYS = CARD_WINDOW_DAYS
# The closes the 1-year Momentum needs (its 252 returns), within the window.
MIN_CLOSES = 253

_ONE_DAY = timedelta(days=1)

Span = tuple[date, date]


def _symbols(symbols: Sequence[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(s.upper() for s in symbols))


def window_start(day: date, window_days: int = WINDOW_DAYS) -> date:
    """The first day of the window ending on `day`."""
    return day - timedelta(days=window_days)


def eligible_universe(
    bars: Bars,
    symbols: Sequence[str],
    day: date,
    min_closes: int = MIN_CLOSES,
    window_days: int = WINDOW_DAYS,
) -> tuple[str, ...]:
    """The `symbols` (upper-cased, in the order given) with at least
    `min_closes` daily closes in the window ending on `day`, `day`'s own
    included. Reads nothing after `day`."""
    wanted = _symbols(symbols)
    if not wanted:
        return ()
    closes = bars.get_closes(wanted, start=window_start(day, window_days), end=day)
    return tuple(s for s in wanted if len(closes[s].dates) >= min_closes)


def _spans(dates: Sequence[date], min_closes: int, window_days: int) -> tuple[Span, ...]:
    """The days (as merged inclusive spans) whose window holds at least
    `min_closes` of `dates` (sorted): for each run of `min_closes`
    consecutive closes, from its last close until its first leaves the
    window."""
    spans: list[Span] = []
    window = timedelta(days=window_days)
    for i in range(min_closes - 1, len(dates)):
        start, end = dates[i], dates[i - min_closes + 1] + window
        if start > end:
            # The run spans a gap longer than the window: never all in it.
            continue
        if spans and start <= spans[-1][1] + _ONE_DAY:
            spans[-1] = (spans[-1][0], max(spans[-1][1], end))
        else:
            spans.append((start, end))
    return tuple(spans)


@dataclass(frozen=True)
class Eligibility:
    """On which days each Symbol is eligible, as merged inclusive spans
    (empty when never)."""

    symbols: tuple[str, ...]
    spans: Mapping[str, tuple[Span, ...]] = field(default_factory=dict)

    @classmethod
    def read(
        cls,
        bars: Bars,
        symbols: Sequence[str],
        min_closes: int = MIN_CLOSES,
        window_days: int = WINDOW_DAYS,
    ) -> Eligibility:
        """Each Symbol's eligibility, from its whole stored history."""
        wanted = _symbols(symbols)
        closes = bars.get_closes(wanted) if wanted else {}
        return cls(
            symbols=wanted,
            spans={s: _spans(closes[s].dates, min_closes, window_days) for s in wanted},
        )

    def first_day(self, symbol: str) -> date | None:
        """The first day `symbol` is eligible, or None when never."""
        spans = self.spans[symbol.upper()]
        return spans[0][0] if spans else None

    def on(self, day: date) -> tuple[str, ...]:
        """The eligible universe on `day` (as `eligible_universe` answers)."""
        return tuple(s for s in self.symbols if any(a <= day <= b for a, b in self.spans[s]))

    def count_on(self, day: date) -> int:
        return len(self.on(day))

    def earliest_with(self, count: int) -> date | None:
        """The first day on which at least `count` Symbols are eligible, or
        None when fewer than `count` ever are at once."""
        if count < 1:
            raise ValueError("count must be at least 1")
        # Sweep: +1 on a span's first day, -1 the day after its last.
        changes: dict[date, int] = {}
        for spans in self.spans.values():
            for a, b in spans:
                changes[a] = changes.get(a, 0) + 1
                changes[b + _ONE_DAY] = changes.get(b + _ONE_DAY, 0) - 1
        eligible = 0
        for day in sorted(changes):
            eligible += changes[day]
            if eligible >= count:
                return day
        return None

    def count_for_share(self, share: float) -> int:
        """How many Symbols make `share` (0 to 1) of them: at least 1."""
        # A hair under, so 0.7 of 10 is 7, not 8.
        return max(1, math.ceil(share * len(self.symbols) - 1e-9))

    def earliest_with_share(self, share: float) -> date | None:
        """The first day on which at least `share` of the Symbols are
        eligible, or None when that share never is."""
        return self.earliest_with(self.count_for_share(share))
