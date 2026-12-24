"""The Training Record (#157, GLOSSARY.md): the history of a Player's
Reveals, showing how often and by how much its choices beat each baseline.

    training_record(db, player) -> TrainingRecordResponse

`player` is who asks (`auth.dependencies.Player`, as `get_player` gives
it): the user gets a record for themselves in person, for each of their
API keys by name (revoked keys too, marked) and for each of their Selection
Rules by name (#159: its Backtests; deleted rules too, marked), so they can
compare themselves with their own rules; a key gets only its own. Each
Player's finished Simulations are grouped by Horizon (shortest first) and
by the method their Reveals were scored with (`method_version`, oldest
first: different methods never mix), with:

  * `reveals`: the `revealed` ones, scored from their stored Reveal (never
    computed here);
  * `failed`: the `reveal_failed` ones, listed (with why; a Blind one's
    reason is generic, like its Reveal's) but left out of every figure;
  * per baseline (Benchmark, equal-weight universe, top N by Vigor): the
    average excess return over it, how many Reveals beat it (an excess above
    0) and that as a rate, over the Reveals it applied to; a top N by Vigor
    that didn't apply (nothing bought) is left out of that baseline's
    figures only;
  * the Simulations themselves, newest first, with their excess returns.

Active and `revealing` Simulations aren't in it, nor (with a warning) a
`revealed` one whose scores aren't stored, which can't happen. It names no date or
instrument, so it discloses nothing a Reveal didn't.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Sequence
from statistics import fmean

from sqlalchemy import select
from sqlalchemy.orm import Session

from asistrader.auth.dependencies import Player
from asistrader.models.db import ApiKey, SelectionRule, Simulation, SimulationReveal, SimulationStatus
from asistrader.models.schemas import (
    TrainingRecordBaselineSchema,
    TrainingRecordHorizonSchema,
    TrainingRecordPlayerRecordSchema,
    TrainingRecordPlayerSchema,
    TrainingRecordResponse,
    TrainingRecordSimulationSchema,
)
from asistrader.simulation import presentation, reveal
from asistrader.simulation.players import PlayerId
from asistrader.simulation.presentation import record_player_view as _record_player
from asistrader.simulation.engine.baselines import BaselineKind
from asistrader.simulation.engine.reveal import METHOD_VERSION, RevealScores

logger = logging.getLogger(__name__)

FINISHED = (SimulationStatus.REVEALED, SimulationStatus.REVEAL_FAILED)


def _players(db: Session, player: Player) -> list[tuple[PlayerId, TrainingRecordPlayerSchema]]:
    """Whose records `player` reads: a key its own; the user themselves,
    every key of theirs and every Selection Rule of theirs (#159), each by
    id."""
    if player.api_key is not None:
        key = player.api_key
        return [(PlayerId.agent(key.id), _record_player(PlayerId.agent(key.id), key.name, revoked=key.revoked_at is not None))]
    keys = db.scalars(select(ApiKey).where(ApiKey.user_id == player.user.id).order_by(ApiKey.id))
    rules = db.scalars(
        select(SelectionRule).where(SelectionRule.user_id == player.user.id).order_by(SelectionRule.id)
    )
    shown = [(PlayerId.user(), _record_player(PlayerId.user(), None))]
    shown += [
        (PlayerId.agent(k.id), _record_player(PlayerId.agent(k.id), k.name, revoked=k.revoked_at is not None))
        for k in keys
    ]
    shown += [
        (PlayerId.rule(r.id), _record_player(PlayerId.rule(r.id), r.name, deleted=r.deleted_at is not None))
        for r in rules
    ]
    return shown


def _scored(simulation: Simulation, scores: RevealScores) -> TrainingRecordSimulationSchema:
    return TrainingRecordSimulationSchema(
        simulation_id=simulation.id,
        mode=simulation.mode,
        status="revealed",
        total_return=scores.player.total_return,
        baselines=presentation.baseline_returns(scores),
        failure=None,
    )


def _failed(simulation: Simulation, row: SimulationReveal | None) -> TrainingRecordSimulationSchema:
    failure = (row.failure if row is not None else None) or "Unknown"
    return TrainingRecordSimulationSchema(
        simulation_id=simulation.id,
        mode=simulation.mode,
        status="reveal_failed",
        total_return=None,
        baselines=[],
        failure=presentation.BLIND_REVEAL_FAILURE if presentation.is_blind(simulation) else failure,
    )


def _baseline(kind: BaselineKind, entries: Sequence[TrainingRecordSimulationSchema]) -> TrainingRecordBaselineSchema:
    excess = [
        b.excess_return
        for e in entries
        for b in e.baselines
        if b.kind == kind and b.applicable and b.excess_return is not None
    ]
    beaten = sum(1 for x in excess if x > 0)
    return TrainingRecordBaselineSchema(
        kind=kind,
        measure=kind.measure,
        scored=len(excess),
        average_excess_return=fmean(excess) if excess else None,
        beaten=beaten,
        beat_rate=beaten / len(excess) if excess else None,
    )


def _horizon(
    months: int, method_version: int, entries: list[TrainingRecordSimulationSchema]
) -> TrainingRecordHorizonSchema:
    scored = [e for e in entries if e.status == "revealed"]
    returns = [e.total_return for e in scored if e.total_return is not None]
    return TrainingRecordHorizonSchema(
        horizon_months=months,
        method_version=method_version,
        reveals=len(scored),
        failed=len(entries) - len(scored),
        average_total_return=fmean(returns) if returns else None,
        baselines=[_baseline(kind, scored) for kind in BaselineKind],
        simulations=entries,
    )


def training_record(db: Session, player: Player) -> TrainingRecordResponse:
    """`player`'s Training Record: the user's own and each of their keys',
    or a key's own (see the module docstring). Reads only what is stored."""
    players = _players(db, player)
    query = select(Simulation).where(Simulation.user_id == player.user.id, Simulation.status.in_(FINISHED))
    if player.api_key is not None:
        query = query.where(Simulation.api_key_id == player.api_key.id)
    simulations = list(db.scalars(query.order_by(Simulation.id.desc())))
    scores = reveal.stored_many(db, simulations)
    failures = reveal.failures_many(db, simulations)

    # Player -> (Horizon, method version) -> entries, newest first.
    grouped: dict[PlayerId, dict[tuple[int, int], list[TrainingRecordSimulationSchema]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for simulation in simulations:
        if simulation.status is SimulationStatus.REVEALED:
            scored = scores.get(simulation.id)
            if scored is None:
                # Stored together with the status, so this can't happen: never count it as a failure.
                logger.warning(
                    "Simulation %d is revealed but has no stored scores: left out of its Training Record",
                    simulation.id,
                )
                continue
            key, entry = (simulation.horizon_months, scored.method_version), _scored(simulation, scored)
        else:
            row = failures.get(simulation.id)
            version = row.method_version if row is not None else METHOD_VERSION
            key, entry = (simulation.horizon_months, version), _failed(simulation, row)
        grouped[PlayerId.of(simulation)][key].append(entry)
    return TrainingRecordResponse(
        players=[
            TrainingRecordPlayerRecordSchema(
                player=shown,
                horizons=[_horizon(m, v, entries) for (m, v), entries in sorted(grouped[pid].items())],
            )
            for pid, shown in players
        ]
    )
