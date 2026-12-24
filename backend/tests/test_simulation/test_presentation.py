"""How a Blind Simulation shows a later Simulation Date's Radar: rebased to
the base fixed when an instrument was first shown, in that later day's Split
basis, so a Split never shows as a jump."""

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
from asistrader.simulation import presentation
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
    return SimulationCard(radar_card(symbol, series, day, benchmark=benchmark), closes[0])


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

    shown = presentation.radar_view(db_session, simulation, radar, random.Random(1))

    (acme,) = shown.instruments
    assert acme.id == "Instrument 1"
    assert acme.last_close.close == pytest.approx(100 * 30.0 * 2 / 50.0)
    assert shown.benchmark.last_close.close == pytest.approx(100 * 2200.0 / 2000.0)
    assert shown.day == (LATER - START).days and shown.date is None
