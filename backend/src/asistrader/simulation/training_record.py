"""The Training Record (#157, GLOSSARY.md): the history of a Player's
Reveals, showing how often and by how much its choices beat each baseline.

    training_record(db, player) -> TrainingRecordResponse

`player` is who asks (`auth.dependencies.Player`, as `get_player` gives
it): the user gets a record for themselves in person and for each of their
API keys by name (revoked keys too, marked); a key gets only its own. Each
Player's finished Simulations are grouped by Horizon (shortest first), with:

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

Active and `revealing` Simulations aren't in it. It names no date or
instrument, so it discloses nothing a Reveal didn't.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from statistics import fmean

from sqlalchemy import select
from sqlalchemy.orm import Session

from asistrader.auth.dependencies import Player
from asistrader.models.db import ApiKey, Simulation, SimulationReveal, SimulationStatus
from asistrader.models.schemas import (
    TrainingRecordBaselineSchema,
    TrainingRecordHorizonSchema,
    TrainingRecordPlayerRecordSchema,
    TrainingRecordPlayerSchema,
    TrainingRecordResponse,
    TrainingRecordSimulationSchema,
)
from asistrader.simulation import presentation, reveal
from asistrader.simulation.engine.baselines import BaselineKind

FINISHED = (SimulationStatus.REVEALED, SimulationStatus.REVEAL_FAILED)


def _players(db: Session, player: Player) -> list[TrainingRecordPlayerSchema]:
    """Whose records `player` reads: a key its own; the user themselves and
    every key of theirs, by id."""
    if player.api_key is not None:
        keys: Sequence[ApiKey] = [player.api_key]
    else:
        keys = list(db.scalars(select(ApiKey).where(ApiKey.user_id == player.user.id).order_by(ApiKey.id)))
    shown = [] if player.api_key is not None else [TrainingRecordPlayerSchema(api_key_id=None, name=None, revoked=False)]
    shown += [TrainingRecordPlayerSchema(api_key_id=k.id, name=k.name, revoked=k.revoked_at is not None) for k in keys]
    return shown


def _entry(simulation: Simulation, failures: dict[int, str | None], scores: dict) -> TrainingRecordSimulationSchema:
    if simulation.status is SimulationStatus.REVEALED and simulation.id in scores:
        s = scores[simulation.id]
        return TrainingRecordSimulationSchema(
            simulation_id=simulation.id,
            mode=simulation.mode,
            status="revealed",
            total_return=s.player.total_return,
            baselines=presentation.baseline_returns(s),
            failure=None,
        )
    failure = failures.get(simulation.id) or "Unknown"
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


def _horizon(months: int, entries: list[TrainingRecordSimulationSchema]) -> TrainingRecordHorizonSchema:
    scored = [e for e in entries if e.status == "revealed"]
    returns = [e.total_return for e in scored if e.total_return is not None]
    return TrainingRecordHorizonSchema(
        horizon_months=months,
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
    failed_ids = [s.id for s in simulations if s.status is SimulationStatus.REVEAL_FAILED]
    failures: dict[int, str | None] = (
        dict(
            db.execute(
                select(SimulationReveal.simulation_id, SimulationReveal.failure).where(
                    SimulationReveal.simulation_id.in_(failed_ids)
                )
            ).all()
        )
        if failed_ids
        else {}
    )

    grouped: dict[int | None, dict[int, list[TrainingRecordSimulationSchema]]] = defaultdict(lambda: defaultdict(list))
    for simulation in simulations:
        grouped[simulation.api_key_id][simulation.horizon_months].append(_entry(simulation, failures, scores))
    return TrainingRecordResponse(
        players=[
            TrainingRecordPlayerRecordSchema(
                player=p,
                horizons=[_horizon(m, entries) for m, entries in sorted(grouped[p.api_key_id].items())],
            )
            for p in players
        ]
    )
