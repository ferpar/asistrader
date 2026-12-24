"""The baselines a Reveal (and later a Backtest) is scored against (#155,
ADR 0011), built from plain data.

  * `BENCHMARK`: all the capital in the Benchmark. A Benchmark is a price
    index (no dividends), so this baseline is a price return.
  * `EQUAL_WEIGHT_UNIVERSE`: the capital split equally over the eligible
    universe of the start date.
  * `TOP_VIGOR`: split equally over the top N of that universe by Vigor on
    the start date (the scores come in as data), N being how many distinct
    instruments the Player bought; not applicable when it bought none.

Each is bought at the moments the Player's orders on the start date would
fill (each instrument at the open of its first session after the start
date), with the same fee and capital, and held to the end of the calendar.
An instrument that can't be bought then (no session, no usable open, no FX
rate) isn't bought at all, and its share stays Cash, as an order closed
unfilled; `filled` lists the members that were bought. Units are fractional
whatever the Simulation's mode (they aren't shown as trades).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import Enum

from asistrader.market_data.fx import FxRateUnavailable
from asistrader.simulation.engine.total_return import (
    Buy,
    Index,
    Scoring,
    excess_return,
    total_return_index,
)


class BaselineKind(str, Enum):
    BENCHMARK = "benchmark"
    EQUAL_WEIGHT_UNIVERSE = "equal_weight_universe"
    TOP_VIGOR = "top_vigor"

    @property
    def measure(self) -> str:
        """What its index measures: the Benchmark, a price index, its price
        return; every other baseline (and the Player) total return."""
        return "price_return" if self is BaselineKind.BENCHMARK else "total_return"


@dataclass(frozen=True)
class Score:
    """A total return (0.05 for 5%) and its daily index (`BASE` first)."""

    total_return: float
    index: tuple[float, ...]

    @classmethod
    def of(cls, index: Index) -> Score:
        return cls(total_return=index.total_return, index=index.values)


@dataclass(frozen=True)
class Baseline:
    """A baseline's members, those actually bought (`filled`), its score and
    the Player's excess return over it; `score` and `excess_return` are None
    when it doesn't apply."""

    kind: BaselineKind
    measure: str
    members: tuple[str, ...]
    filled: tuple[str, ...]
    score: Score | None
    excess_return: float | None


def next_session_buys(scoring: Scoring, symbols: Sequence[str], amount: float) -> list[Buy]:
    """A Buy of `amount` (in the index's currency, fee included) of each of
    `symbols` at the open of its first session after the start date, by the
    calendar's end: fractional units, `scoring.fee`. A Symbol whose first
    session there has no usable open, or no FX rate, or without a session,
    isn't bought."""
    if not scoring.calendar:
        return []
    after, until = scoring.calendar[0], scoring.calendar[-1]
    buys: list[Buy] = []
    for symbol in symbols:
        key = symbol.upper()
        session = next((b for b in scoring.bars.get(key, ()) if after < b.date <= until), None)
        if session is None or session.open is None or session.open <= 0 or key not in scoring.currency_of:
            continue
        try:
            fx = scoring.table.carried_factor(scoring.currency_of[key], scoring.currency, session.date)
        except FxRateUnavailable:
            continue
        units = amount / (1 + scoring.fee) / fx / session.open
        buys.append(Buy(day=session.date, symbol=key, units=units, price=session.open, cost=amount, fx=fx))
    return buys


def equal_weight(scoring: Scoring, symbols: Sequence[str]) -> tuple[Index, tuple[str, ...]]:
    """The index of the capital split equally over `symbols`, each share
    bought by `next_session_buys` and held; and the Symbols bought. All
    Cash, flat at `BASE`, without symbols."""
    members = list(dict.fromkeys(s.upper() for s in symbols))
    buys = next_session_buys(scoring, members, scoring.capital / len(members)) if members else []
    return total_return_index(scoring, buys), tuple(b.symbol for b in buys)


def top_by_score(scores: Mapping[str, float | None], n: int) -> tuple[str, ...]:
    """The `n` Symbols with the highest scores (ties by Symbol); fewer when
    fewer have one."""
    if n <= 0:
        return ()
    ranked = sorted((-score, symbol.upper()) for symbol, score in scores.items() if score is not None)
    return tuple(symbol for _, symbol in ranked[:n])


def baselines(
    scoring: Scoring,
    player: Index,
    benchmark: str,
    universe: Sequence[str],
    vigor: Mapping[str, float | None],
    instruments_bought: int,
) -> tuple[Baseline, ...]:
    """The three baselines against `player`'s index: the `benchmark`, the
    equal-weight `universe`, and its top `instruments_bought` by `vigor`
    (each member's Vigor on the start date)."""

    def baseline(kind: BaselineKind, members: Sequence[str], applicable: bool = True) -> Baseline:
        if not applicable:
            return Baseline(kind, kind.measure, (), (), None, None)
        index, filled = equal_weight(scoring, members)
        return Baseline(
            kind=kind,
            measure=kind.measure,
            members=tuple(m.upper() for m in members),
            filled=filled,
            score=Score.of(index),
            excess_return=excess_return(player, index),
        )

    in_universe = {s.upper() for s in universe}
    top = top_by_score({s: v for s, v in vigor.items() if s.upper() in in_universe}, instruments_bought)
    return (
        baseline(BaselineKind.BENCHMARK, [benchmark]),
        baseline(BaselineKind.EQUAL_WEIGHT_UNIVERSE, universe),
        baseline(BaselineKind.TOP_VIGOR, top, applicable=instruments_bought > 0),
    )

