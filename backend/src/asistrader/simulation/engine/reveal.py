"""A Reveal's scores (#155, ADR 0011): the Player's total-return index
against the baselines', as stored.

`score` is the whole computation from plain data: the Player's fills, the
start date's universe, each member's Vigor on the start date and how many
distinct instruments the Player bought. `METHOD_VERSION` is stored with each
Reveal, so a Reveal scored by an earlier method can be told apart (and
recomputed) if the method changes.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from asistrader.simulation.engine.baselines import Baseline, Score, baselines
from asistrader.simulation.engine.total_return import Fill, Scoring, total_return_index

#: 1: total return from each fill's price (open to close raw on the fill
#: day, then adjusted closes), Cash earning nothing; baselines bought at
#: each instrument's next open after the start date, fractional units.
METHOD_VERSION = 1


@dataclass(frozen=True)
class RevealScores:
    """What a Reveal stores: the scoring method's version, the sessions the
    indexes are on (the start date first, the Horizon last), how many
    distinct instruments the Player bought (the top-Vigor baseline's N), the
    Player's score and the baselines'."""

    method_version: int
    dates: tuple[date, ...]
    instruments_bought: int
    player: Score
    baselines: tuple[Baseline, ...]


def score(
    scoring: Scoring,
    fills: Sequence[Fill],
    benchmark: str,
    universe: Sequence[str],
    vigor: Mapping[str, float | None],
    instruments_bought: int,
) -> RevealScores:
    """Score a Player's `fills` against the baselines (`baselines.baselines`)."""
    player = total_return_index(scoring, fills)
    return RevealScores(
        method_version=METHOD_VERSION,
        dates=tuple(scoring.calendar),
        instruments_bought=instruments_bought,
        player=Score.of(player),
        baselines=baselines(scoring, player, benchmark, universe, vigor, instruments_bought),
    )
