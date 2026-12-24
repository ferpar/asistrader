"""The Training Record (#157, `simulation.training_record`): per Player, by
Horizon, how many Reveals, the average excess return over each baseline and
how often it beat each one. A `reveal_failed` Simulation is listed, not
scored; a baseline that didn't apply (top N by Vigor with nothing bought)
is left out of that baseline's figures. A key sees only its own record.

Also the reads the Simulations tab needs besides it: a revealed
Simulation's scores in the list, and the Simulated Portfolio's Performance
Index series up to the Simulation Date (disguised while it runs).
"""

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from asistrader.auth.dependencies import Player
from asistrader.models.db import (
    ApiKey,
    ApiKeyScope,
    Simulation,
    SimulationMode,
    SimulationReveal,
    SimulationStatus,
    User,
)
from asistrader.simulation import reveal, training_record
from asistrader.simulation.engine.baselines import Baseline, BaselineKind, Score
from asistrader.simulation.engine.reveal import METHOD_VERSION, RevealScores
from asistrader.simulation.presentation import BLIND_REVEAL_FAILURE

DAY = date(2019, 6, 3)
END = date(2019, 9, 3)
KINDS = (BaselineKind.BENCHMARK, BaselineKind.EQUAL_WEIGHT_UNIVERSE, BaselineKind.TOP_VIGOR)


def scores(player_return: float, excess: tuple[float, float, float | None], method_version: int = METHOD_VERSION) -> dict:
    """Stored scores: the Player's total return and its excess over each
    baseline (None: the baseline didn't apply)."""

    def score(r: float) -> Score:
        return Score(total_return=r, index=(100.0, 100.0 * (1 + r)))

    baselines = tuple(
        Baseline(
            kind=kind,
            measure=kind.measure,
            members=(),
            filled=(),
            score=None if e is None else score(player_return - e),
            excess_return=e,
        )
        for kind, e in zip(KINDS, excess)
    )
    revealed = RevealScores(
        method_version=method_version,
        dates=(DAY, END),
        instruments_bought=1 if excess[2] is not None else 0,
        player=score(player_return),
        baselines=baselines,
    )
    return reveal._SCORES.dump_python(revealed, mode="json")


@pytest.fixture
def keys(db_session: Session, sample_user: User) -> tuple[ApiKey, ApiKey]:
    live = ApiKey(user_id=sample_user.id, name="Claude", key_hash="a", scope=ApiKeyScope.SIMULATION)
    revoked = ApiKey(
        user_id=sample_user.id,
        name="Old agent",
        key_hash="b",
        scope=ApiKeyScope.SIMULATION,
        revoked_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )
    db_session.add_all([live, revoked])
    db_session.commit()
    return live, revoked


def simulation(
    db: Session,
    user: User,
    *,
    status: SimulationStatus = SimulationStatus.REVEALED,
    horizon: int = 3,
    key: ApiKey | None = None,
    mode: SimulationMode = SimulationMode.BLIND,
    stored: dict | None = None,
    failure: str | None = None,
    method_version: int = METHOD_VERSION,
) -> Simulation:
    sim = Simulation(
        user_id=user.id,
        api_key_id=key.id if key else None,
        mode=mode,
        status=status,
        horizon_months=horizon,
        benchmark="^GSPC",
        currency="EUR",
        capital=Decimal(10_000),
        fee=Decimal("0.001"),
        start_date=DAY,
        simulation_date=END if status is not SimulationStatus.ACTIVE else DAY,
    )
    db.add(sim)
    db.flush()
    if stored is not None or failure is not None:
        db.add(
            SimulationReveal(
                simulation_id=sim.id,
                method_version=method_version,
                instruments_bought=None if stored is None else stored["instruments_bought"],
                scores=stored,
                failure=failure,
            )
        )
    db.commit()
    return sim


def by_kind(baselines: list) -> dict:
    return {b.kind: b for b in baselines}


def test_a_users_record_groups_their_reveals_by_horizon(db_session: Session, sample_user: User, keys) -> None:
    simulation(db_session, sample_user, stored=scores(0.10, (0.04, -0.02, 0.01)))
    simulation(db_session, sample_user, stored=scores(0.02, (-0.01, 0.03, None)))
    simulation(db_session, sample_user, horizon=6, stored=scores(0.05, (0.05, 0.05, 0.05)))
    # Not revealed yet: not in the record.
    simulation(db_session, sample_user, status=SimulationStatus.ACTIVE)
    simulation(db_session, sample_user, status=SimulationStatus.REVEALING)

    record = training_record.training_record(db_session, Player(user=sample_user))

    you = record.players[0]
    assert you.player.api_key_id is None and you.player.name is None and not you.player.revoked
    assert [h.horizon_months for h in you.horizons] == [3, 6]
    three = you.horizons[0]
    assert three.reveals == 2 and three.failed == 0
    assert three.average_total_return == pytest.approx(0.06)
    stats = by_kind(three.baselines)
    assert stats[BaselineKind.BENCHMARK].measure == "price_return"
    assert stats[BaselineKind.BENCHMARK].scored == 2
    assert stats[BaselineKind.BENCHMARK].average_excess_return == pytest.approx(0.015)
    assert stats[BaselineKind.BENCHMARK].beaten == 1
    assert stats[BaselineKind.BENCHMARK].beat_rate == pytest.approx(0.5)
    assert stats[BaselineKind.EQUAL_WEIGHT_UNIVERSE].average_excess_return == pytest.approx(0.005)
    # The top N by Vigor didn't apply to the second one: left out of its figures.
    top = stats[BaselineKind.TOP_VIGOR]
    assert top.scored == 1 and top.average_excess_return == pytest.approx(0.01)
    assert top.beaten == 1 and top.beat_rate == pytest.approx(1.0)
    # Every Reveal is listed with its excess returns.
    assert [e.status for e in three.simulations] == ["revealed", "revealed"]
    second = three.simulations[0]  # newest first
    assert second.total_return == pytest.approx(0.02)
    assert {b.kind: b.excess_return for b in second.baselines}[BaselineKind.TOP_VIGOR] is None


def test_every_key_is_a_player_revoked_ones_included_and_marked(
    db_session: Session, sample_user: User, keys
) -> None:
    live, revoked = keys
    simulation(db_session, sample_user, key=live, stored=scores(0.03, (0.01, 0.01, 0.01)))
    simulation(db_session, sample_user, key=revoked, horizon=12, stored=scores(-0.03, (-0.01, -0.02, -0.03)))

    record = training_record.training_record(db_session, Player(user=sample_user))

    assert [(p.player.api_key_id, p.player.name, p.player.revoked) for p in record.players] == [
        (None, None, False),
        (live.id, "Claude", False),
        (revoked.id, "Old agent", True),
    ]
    you, claude, old = record.players
    assert you.horizons == []
    assert claude.horizons[0].reveals == 1
    old_stats = by_kind(old.horizons[0].baselines)
    assert old.horizons[0].horizon_months == 12
    assert old_stats[BaselineKind.BENCHMARK].beaten == 0
    assert old_stats[BaselineKind.BENCHMARK].beat_rate == 0.0


def test_a_failed_reveal_is_listed_but_not_scored(db_session: Session, sample_user: User, keys) -> None:
    simulation(db_session, sample_user, stored=scores(0.10, (0.04, -0.02, 0.01)))
    blind = simulation(
        db_session, sample_user, status=SimulationStatus.REVEAL_FAILED, failure="No bars for ACME on 2019-06-04"
    )
    named = simulation(
        db_session,
        sample_user,
        status=SimulationStatus.REVEAL_FAILED,
        mode=SimulationMode.NAMED,
        failure="No bars for ACME on 2019-06-04",
    )

    three = training_record.training_record(db_session, Player(user=sample_user)).players[0].horizons[0]

    assert three.reveals == 1 and three.failed == 2
    assert by_kind(three.baselines)[BaselineKind.BENCHMARK].scored == 1
    failed = {e.simulation_id: e for e in three.simulations if e.status == "reveal_failed"}
    assert failed[named.id].total_return is None and failed[named.id].baselines == []
    assert failed[named.id].failure == "No bars for ACME on 2019-06-04"
    # A Blind one's reason may name what it hid.
    assert failed[blind.id].failure == BLIND_REVEAL_FAILURE


def test_a_horizon_with_only_failures_has_no_averages(db_session: Session, sample_user: User) -> None:
    simulation(db_session, sample_user, status=SimulationStatus.REVEAL_FAILED, failure="boom")

    three = training_record.training_record(db_session, Player(user=sample_user)).players[0].horizons[0]

    assert three.reveals == 0 and three.average_total_return is None
    for b in three.baselines:
        assert b.scored == 0 and b.average_excess_return is None and b.beat_rate is None


def test_reveals_scored_by_different_methods_never_mix(db_session: Session, sample_user: User) -> None:
    simulation(db_session, sample_user, stored=scores(0.10, (0.04, -0.02, 0.01), method_version=1), method_version=1)
    simulation(db_session, sample_user, stored=scores(0.02, (-0.01, 0.03, None), method_version=2), method_version=2)
    simulation(db_session, sample_user, status=SimulationStatus.REVEAL_FAILED, failure="boom", method_version=2)

    horizons = training_record.training_record(db_session, Player(user=sample_user)).players[0].horizons

    assert [(h.horizon_months, h.method_version, h.reveals, h.failed) for h in horizons] == [(3, 1, 1, 0), (3, 2, 1, 1)]
    assert horizons[0].average_total_return == pytest.approx(0.10)
    assert horizons[1].average_total_return == pytest.approx(0.02)


def test_a_revealed_simulation_without_stored_scores_is_left_out_not_failed(
    db_session: Session, sample_user: User, caplog: pytest.LogCaptureFixture
) -> None:
    simulation(db_session, sample_user, stored=scores(0.10, (0.04, -0.02, 0.01)))
    broken = simulation(db_session, sample_user)  # revealed, nothing stored

    with caplog.at_level("WARNING"):
        [three] = training_record.training_record(db_session, Player(user=sample_user)).players[0].horizons

    assert three.reveals == 1 and three.failed == 0
    assert broken.id not in [e.simulation_id for e in three.simulations]
    assert f"Simulation {broken.id} is revealed but has no stored scores" in caplog.text


def test_a_key_sees_only_its_own_record(db_session: Session, sample_user: User, keys) -> None:
    live, revoked = keys
    simulation(db_session, sample_user, stored=scores(0.10, (0.04, -0.02, 0.01)))
    simulation(db_session, sample_user, key=live, stored=scores(0.03, (0.01, 0.01, 0.01)))
    simulation(db_session, sample_user, key=revoked, stored=scores(0.03, (0.01, 0.01, 0.01)))

    record = training_record.training_record(db_session, Player(user=sample_user, api_key=live))

    assert [p.player.api_key_id for p in record.players] == [live.id]
    assert record.players[0].horizons[0].reveals == 1


def test_another_users_simulations_are_not_counted(db_session: Session, sample_user: User) -> None:
    other = User(id=2, email="other@example.com", hashed_password="x", is_active=True)
    db_session.add(other)
    db_session.commit()
    simulation(db_session, other, stored=scores(0.10, (0.04, -0.02, 0.01)))

    record = training_record.training_record(db_session, Player(user=sample_user))

    assert record.players[0].horizons == []


# --- Through the API -----------------------------------------------------------


def test_the_training_record_endpoint(
    client: TestClient, auth_headers: dict[str, str], db_session: Session, sample_user: User
) -> None:
    created = client.post("/api/api-keys", json={"name": "Claude"}, headers=auth_headers).json()
    key = db_session.get(ApiKey, created["api_key"]["id"])
    simulation(db_session, sample_user, stored=scores(0.10, (0.04, -0.02, 0.01)))
    simulation(db_session, sample_user, key=key, stored=scores(0.03, (0.01, 0.01, 0.01)))

    mine = client.get("/api/simulations/training-record", headers=auth_headers)
    assert mine.status_code == 200, mine.text
    assert [p["player"]["name"] for p in mine.json()["players"]] == [None, "Claude"]

    theirs = client.get(
        "/api/simulations/training-record", headers={"Authorization": f"Bearer {created['key']}"}
    ).json()
    assert [p["player"]["name"] for p in theirs["players"]] == ["Claude"]
    # Nothing in it names a date.
    assert "2019" not in mine.text


def test_the_list_shows_a_revealed_simulations_returns_and_nothing_before(
    client: TestClient, auth_headers: dict[str, str], db_session: Session, sample_user: User
) -> None:
    revealed = simulation(db_session, sample_user, stored=scores(0.10, (0.04, -0.02, None)))
    running = simulation(db_session, sample_user, status=SimulationStatus.ACTIVE)
    failed = simulation(db_session, sample_user, status=SimulationStatus.REVEAL_FAILED, failure="boom")

    listed = {s["id"]: s for s in client.get("/api/simulations", headers=auth_headers).json()["simulations"]}

    summary = listed[revealed.id]["reveal"]
    assert summary["total_return"] == pytest.approx(0.10)
    assert [(b["kind"], b["applicable"]) for b in summary["baselines"]] == [
        ("benchmark", True),
        ("equal_weight_universe", True),
        ("top_vigor", False),
    ]
    assert summary["baselines"][0]["excess_return"] == pytest.approx(0.04)
    assert summary["baselines"][2]["excess_return"] is None
    assert listed[running.id]["reveal"] is None
    assert listed[failed.id]["reveal"] is None
