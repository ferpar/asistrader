"""How a Blind Simulation shows a Radar: rebased to the base fixed when an
instrument was first shown, in the shown day's Split basis (so a Split never
shows as a jump), and every series on the Benchmark's sessions."""

import math
import random
from collections.abc import Iterator
from dataclasses import replace
from datetime import date, timedelta

import pytest
from sqlalchemy.orm import Session

from asistrader.market_data import wiring
from asistrader.market_data.bars import CloseSeries
from asistrader.market_data.splits.fake import FakeSplits
from asistrader.models.db import Simulation, SimulationInstrument, SimulationMode, User
from asistrader.simulation import presentation, service
from asistrader.simulation.engine.cards import radar_card
from asistrader.simulation.engine.radar import SimulationCard, SimulationRadar

START = date(2019, 6, 3)
LATER = date(2019, 9, 2)


@pytest.fixture
def splits() -> Iterator[FakeSplits]:
    fake = FakeSplits()
    previous = wiring.install(replace(wiring.current(), splits=wiring.shared(fake)))
    yield fake
    wiring.install(previous)


def card(symbol: str, closes: list[float], day: date, benchmark: bool = False) -> SimulationCard:
    dates = tuple(day - timedelta(days=len(closes) - 1 - i) for i in range(len(closes)))
    series = CloseSeries(dates, tuple(closes), tuple(closes))
    return SimulationCard(radar_card(symbol, series, day, benchmark=benchmark), closes[0], dates)


def test_a_later_radar_is_rebased_in_its_own_split_basis(
    db_session: Session, sample_user: User, splits: FakeSplits
) -> None:
    simulation = Simulation(
        user_id=sample_user.id,
        mode=SimulationMode.BLIND,
        horizon_months=6,
        benchmark="^GSPC",
        currency="USD",
        capital=10_000,
        fee=0.001,
        start_date=START,
        simulation_date=LATER,
    )
    db_session.add(simulation)
    db_session.flush()
    # First shown on START, its window starting at 50 then.
    db_session.add_all(
        [
            SimulationInstrument(simulation_id=simulation.id, kind="instrument", symbol="ACME", alias=1, base=50.0, base_day=START),
            SimulationInstrument(simulation_id=simulation.id, kind="benchmark", symbol="^GSPC", alias=None, base=2000.0, base_day=START),
        ]
    )
    db_session.commit()
    # A 2-for-1 between START and LATER: LATER's closes are half the levels.
    splits.add_split("ACME", date(2019, 7, 1), 2)
    splits.add_split("ACME", date(2019, 12, 1), 5)  # after LATER: not its basis
    radar = SimulationRadar(
        day=LATER,
        currency="USD",
        instruments={"ACME": card("ACME", [20.0, 30.0], LATER)},
        benchmarks={"^GSPC": card("^GSPC", [2100.0, 2200.0], LATER, benchmark=True)},
    )

    disguises = service.disguises(db_session, simulation, radar, random.Random(1))
    shown = presentation.radar_view(simulation, radar, 61, disguises=disguises)

    (acme,) = shown.instruments
    assert acme.id == "Instrument 1"
    assert acme.last_close.close == pytest.approx(100 * 30.0 * 2 / 50.0)
    assert shown.benchmark.last_close.close == pytest.approx(100 * 2200.0 / 2000.0)
    assert shown.sessions_elapsed == 61 and shown.date is None


def test_a_card_shows_the_engine_s_clean_momentum(sample_user: User) -> None:
    simulation = Simulation(
        id=1, user_id=sample_user.id, mode=SimulationMode.NAMED, benchmark="^GSPC", currency="USD", simulation_date=LATER
    )
    closes = [100 + 0.2 * i + 8 * math.sin(i / 9) for i in range(253)]
    acme = card("ACME", closes, LATER)
    radar = SimulationRadar(
        day=LATER,
        currency="USD",
        instruments={"ACME": acme},
        benchmarks={"^GSPC": card("^GSPC", closes, LATER, benchmark=True)},
    )

    shown = presentation.radar_view(simulation, radar, 61)

    engine = acme.card.clean_momentum
    values = [v for fit in (engine.fit1m, engine.fit3m, engine.fit6m, engine.fit1y) for v in (fit.trend, fit.r2)]
    # Nine different figures, and none the Momentum Score: a swap would show.
    assert len({*values, engine.score, acme.card.momentum.score}) == 10
    assert shown.instruments[0].clean_momentum.model_dump() == {
        "fit1m": {"trend": engine.fit1m.trend, "r2": engine.fit1m.r2},
        "fit3m": {"trend": engine.fit3m.trend, "r2": engine.fit3m.r2},
        "fit6m": {"trend": engine.fit6m.trend, "r2": engine.fit6m.r2},
        "fit1y": {"trend": engine.fit1y.trend, "r2": engine.fit1y.r2},
        "score": engine.score,
    }
    assert shown.benchmark.clean_momentum is None


def test_a_blind_series_is_read_on_the_benchmark_s_last_sessions() -> None:
    bench = tuple(date(2019, 1, 1) + timedelta(days=i) for i in range(300))
    grid = presentation._Grid(bench)
    assert len(grid.served) == presentation.BLIND_SESSIONS
    first = grid.served[0]

    # An instrument that skipped the grid's second session and traded one
    # the Benchmark didn't: carried over, never a gap.
    assert grid.series([1.0, 3.0], [first, first + timedelta(days=2)])[:3] == [1.0, 1.0, 3.0]
    assert grid.series([5.0], [first + timedelta(days=1)])[:2] == [None, 5.0]
    assert grid.index(first) == 0
    assert grid.index(bench[-1]) == presentation.BLIND_SESSIONS - 1
    assert grid.index(bench[0]) == -(len(bench) - presentation.BLIND_SESSIONS)
