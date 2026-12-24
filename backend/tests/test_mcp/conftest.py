"""A hand-built market for the MCP server's tests (#156): three USD
instruments and the S&P 500 on every weekday from 2015 to today, so a
Simulation can start on any day."""

from collections.abc import Iterator
from dataclasses import replace
from datetime import date, timedelta

import pytest
from procrastinate.testing import InMemoryConnector
from sqlalchemy.orm import Session

from asistrader import tasks
from asistrader.market_data import wiring
from asistrader.market_data.bars import Bar
from asistrader.market_data.bars.fake import FakeBars
from asistrader.market_data.fx.fake import FakeFx
from asistrader.market_data.splits.fake import FakeSplits
from asistrader.models.db import Benchmark, Ticker
from asistrader.queue import app as queue_app
from asistrader.services.vigor.score import Vigor
from asistrader.services.vigor.service import SeriesVigor
from asistrader.simulation import reveal

#: Symbol: (first close, daily growth, name).
INSTRUMENTS = {
    "ACME": (20.0, 0.0004, "Acme Corp"),
    "BOLT": (300.0, -0.0001, "Bolt Industries"),
    "CRUX": (5.0, 0.0006, "Crux Holdings"),
}
BENCHMARK = ("^GSPC", 2000.0, 0.0003)


def weekdays(start: date, end: date) -> list[date]:
    out, day = [], start
    while day <= end:
        if day.weekday() < 5:
            out.append(day)
        day += timedelta(days=1)
    return out


DAYS = weekdays(date(2015, 1, 1), date.today())


def price(first: float, growth: float, i: int) -> float:
    return first * (1 + growth * i) + (first * 0.02 if i % 6 < 3 else -first * 0.02)


def series(first: float, growth: float) -> list[Bar]:
    return [Bar(d, p, p, p, p, p, 1.0) for i, d in enumerate(DAYS) for p in [price(first, growth, i)]]


@pytest.fixture
def market() -> Iterator[FakeBars]:
    bars, fx, splits = FakeBars(), FakeFx(), FakeSplits()
    for symbol, (first, growth, _) in INSTRUMENTS.items():
        bars.add_bars(symbol, series(first, growth))
    bars.add_bars(BENCHMARK[0], series(BENCHMARK[1], BENCHMARK[2]))
    previous = wiring.install(
        replace(wiring.current(), bars=wiring.shared(bars), fx=wiring.shared(fx), splits=wiring.shared(splits))
    )
    yield bars
    wiring.install(previous)


@pytest.fixture(autouse=True)
def universe(db_session: Session, market: FakeBars) -> None:
    db_session.add_all(
        [Ticker(symbol=s, name=name, currency="USD") for s, (_, _, name) in INSTRUMENTS.items()]
        + [Benchmark(symbol=BENCHMARK[0], name="S&P 500", currency="USD")]
    )
    db_session.commit()


@pytest.fixture(autouse=True)
def vigor(monkeypatch: pytest.MonkeyPatch) -> None:
    """Vigor on the start date, stubbed for the Reveal's top-by-Vigor baseline."""

    def instrument_vigor(bars, symbols, as_of=None):
        return {s.upper(): SeriesVigor(as_of, Vigor(50.0, ())) for s in symbols}

    monkeypatch.setattr(reveal, "instrument_vigor", instrument_vigor)


@pytest.fixture
def run_jobs(queue_connector: InMemoryConnector, db_session: Session, monkeypatch: pytest.MonkeyPatch):
    """Run the queued Simulation jobs, as the `simulation` worker would
    (awaited: the MCP tests run in an event loop)."""
    monkeypatch.setattr(queue_app.periodic_registry, "periodic_tasks", {})

    async def run() -> None:
        await queue_app.run_worker_async(
            queues=[tasks.SIMULATION_QUEUE], wait=False, install_signal_handlers=False, listen_notify=False
        )
        db_session.expire_all()

    return run
