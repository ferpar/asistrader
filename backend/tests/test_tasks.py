"""The worker's tasks (ADR 0008): the hourly Vigor history refresh, the
refresh a write queues for the series it changed, and queue maintenance.

The queue is procrastinate's in-memory connector (`queue_connector`, autouse
in conftest); `run_jobs` runs what is queued, as the worker would."""

import asyncio
import logging
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from procrastinate.testing import InMemoryConnector
from sqlalchemy import select
from sqlalchemy.orm import Session

from asistrader import tasks
from asistrader.models.db import Basket, BasketMember, MarketData, Ticker, User, VigorSeries
from asistrader.queue import DEFAULT_RETRY, app as queue_app
from asistrader.services.daily_series import business_days
from asistrader.services.vigor import history

pytestmark = pytest.mark.usefixtures("signed_in")

DAYS = list(business_days(date.today() - timedelta(days=500), history.last_finished_day()))


def seed(db: Session, symbol: str) -> None:
    db.add(Ticker(symbol=symbol, name=f"{symbol} Inc", currency="USD"))
    db.add_all(
        MarketData(ticker=symbol, date=d, open=c, high=c, low=c, close=c, adj_close=c, volume=0)
        for d, c in ((d, 100 * 1.001**i) for i, d in enumerate(DAYS))
    )
    db.commit()


def queued(connector: InMemoryConnector) -> list[tuple[str, dict, str | None]]:
    """The jobs waiting to run: (task, arguments, queueing lock)."""
    return [
        (job["task_name"].rsplit(".", 1)[-1], job["args"], job["queueing_lock"])
        for job in connector.jobs.values()
        if job["status"] == "todo"
    ]


def series_jobs(connector: InMemoryConnector) -> list[str]:
    return sorted(args["series"] for name, args, _ in queued(connector) if name == "refresh_vigor_series")


@pytest.fixture
def run_jobs(queue_connector: InMemoryConnector, db_session: Session, monkeypatch: pytest.MonkeyPatch):
    """Run the queued jobs until none is left to run now, as the worker
    would. Periodic tasks are left out so it never defers a run by itself."""
    monkeypatch.setattr(queue_app.periodic_registry, "periodic_tasks", {})

    def run() -> None:
        asyncio.run(queue_app.run_worker_async(wait=False, install_signal_handlers=False, listen_notify=False))
        db_session.expire_all()

    return run


def stored(db: Session) -> set[str]:
    return {f"{s.kind}:{s.key}" for s in db.scalars(select(VigorSeries))}


# --- Registration -------------------------------------------------------------


def test_the_worker_knows_the_periodic_tasks() -> None:
    queue_app.perform_import_paths()
    periodic = {t.task.name: t.cron for t in queue_app.periodic_registry.periodic_tasks.values()}
    assert periodic == {
        "asistrader.tasks.retry_stalled_jobs": "*/10 * * * *",
        "asistrader.tasks.prune_finished_jobs": "30 3 * * *",
        # Every hour, at a quarter to: Split Adjustments of live Trades.
        "asistrader.tasks.apply_split_adjustments": "45 * * * *",
        # Every hour, at a quarter past.
        "asistrader.tasks.refresh_vigor_history": "15 * * * *",
        # Daily: Simulations left running past their Horizon (#155).
        "asistrader.tasks.reveal_stale_simulations": "0 4 * * *",
    }


def test_vigor_history_jobs_never_overlap() -> None:
    queue_app.perform_import_paths()
    hourly = queue_app.tasks["asistrader.tasks.refresh_vigor_history"]
    series = queue_app.tasks["asistrader.tasks.refresh_vigor_series"]
    # At most one hourly run waits; it and every series refresh share a lock.
    assert hourly.queueing_lock == "refresh_vigor_history"
    assert hourly.lock == series.lock == tasks.VIGOR_HISTORY_LOCK
    assert series.retry_strategy is DEFAULT_RETRY


def test_simulation_jobs_run_on_their_own_queue() -> None:
    queue_app.perform_import_paths()
    radar = queue_app.tasks["asistrader.tasks.compute_simulation_radar"]
    reveal = queue_app.tasks["asistrader.tasks.compute_simulation_reveal"]
    stale = queue_app.tasks["asistrader.tasks.reveal_stale_simulations"]
    step = queue_app.tasks["asistrader.tasks.backtest_step"]
    assert radar.queue == reveal.queue == stale.queue == step.queue == tasks.SIMULATION_QUEUE == "simulation"
    assert radar.retry_strategy is reveal.retry_strategy is step.retry_strategy is DEFAULT_RETRY
    assert stale.queueing_lock == "reveal_stale_simulations"
    # Every other task stays on the default worker's queues (procrastinate's
    # own on `builtin`).
    simulation = {radar.name, reveal.name, stale.name, step.name}
    others = {t.queue for name, t in queue_app.tasks.items() if name not in simulation}
    assert others == {"default", "builtin"}


# --- The task bodies ----------------------------------------------------------


def test_the_hourly_run_refreshes_every_series(db_session: Session, sample_user: User) -> None:
    seed(db_session, "UPP")
    db_session.add(Basket(kind="curated", name="Up", slug="up", members=[BasketMember(ticker="UPP")]))
    db_session.commit()

    rows = asyncio.run(tasks.refresh_vigor_history(timestamp=0))

    assert rows > 0
    assert stored(db_session) == {"instrument:UPP", "basket:1"}
    state = db_session.scalars(select(VigorSeries).where(VigorSeries.kind == "basket")).one()
    assert state.last_day == DAYS[-1]


def test_a_series_refresh_refreshes_only_that_series(db_session: Session, sample_user: User) -> None:
    seed(db_session, "UPP")
    db_session.add(Basket(kind="curated", name="Up", slug="up", members=[BasketMember(ticker="UPP")]))
    db_session.commit()

    asyncio.run(tasks.refresh_vigor_series(series="basket:1"))

    assert stored(db_session) == {"basket:1"}


# --- Writes queue the refresh of what they changed ----------------------------


def test_creating_a_basket_queues_its_refresh(
    client: TestClient, db_session: Session, queue_connector: InMemoryConnector, run_jobs
) -> None:
    seed(db_session, "UPP")
    created = client.post("/api/baskets", json={"name": "Mine"})
    assert created.status_code == 201, created.text
    basket_id = created.json()["id"]

    assert queued(queue_connector) == [
        ("refresh_vigor_series", {"series": f"basket:{basket_id}"}, f"refresh_vigor_series:basket:{basket_id}")
    ]

    added = client.post(f"/api/baskets/{basket_id}/members", json={"symbol": "UPP"})
    assert added.status_code == 201, added.text
    # Still waiting: the queueing lock collapses the second refresh into it.
    assert series_jobs(queue_connector) == [f"basket:{basket_id}"]

    run_jobs()
    assert stored(db_session) == {f"basket:{basket_id}"}
    assert queued(queue_connector) == []


def test_each_basket_write_queues_the_baskets_refresh(
    client: TestClient, db_session: Session, queue_connector: InMemoryConnector, run_jobs
) -> None:
    seed(db_session, "UPP")
    seed(db_session, "DWN")
    curated = Basket(kind="curated", name="Up", slug="up", members=[BasketMember(ticker="UPP")])
    db_session.add(curated)
    db_session.commit()

    copy = client.post(f"/api/baskets/{curated.id}/copy", json={"name": "Copy"}).json()
    assert series_jobs(queue_connector) == [f"basket:{copy['id']}"]
    run_jobs()

    client.delete(f"/api/baskets/{copy['id']}/members/UPP")
    assert series_jobs(queue_connector) == [f"basket:{copy['id']}"]
    run_jobs()

    # A rename changes no input: nothing queued.
    client.patch(f"/api/baskets/{copy['id']}", json={"name": "Renamed"})
    assert queued(queue_connector) == []


def test_a_rejected_write_queues_nothing(
    client: TestClient, db_session: Session, queue_connector: InMemoryConnector
) -> None:
    seed(db_session, "UPP")
    basket_id = client.post("/api/baskets", json={"name": "Mine"}).json()["id"]
    client.post(f"/api/baskets/{basket_id}/members", json={"symbol": "UPP"})
    queue_connector.reset()

    again = client.post(f"/api/baskets/{basket_id}/members", json={"symbol": "UPP"})
    assert again.status_code == 409
    assert queued(queue_connector) == []


def test_portfolio_writes_queue_the_portfolio_and_its_instruments(
    client: TestClient, db_session: Session, queue_connector: InMemoryConnector, run_jobs
) -> None:
    seed(db_session, "UPP")
    portfolio = client.post("/api/portfolios", json={"name": "Main", "currency": "USD"})
    assert portfolio.status_code == 201, portfolio.text
    pid = portfolio.json()["portfolio"]["id"]
    assert series_jobs(queue_connector) == [f"portfolio:{pid}"]
    run_jobs()

    buy = {"kind": "buy", "date": DAYS[-30].isoformat(), "ticker": "UPP", "units": 10, "price": 100, "fees": 0, "fx_rate": 1}
    created = client.post(f"/api/portfolios/{pid}/transactions", json=buy)
    assert created.status_code == 201, created.text
    # The Holding is ranked by TTRR, so its instrument's series is refreshed too.
    assert series_jobs(queue_connector) == ["instrument:UPP", f"portfolio:{pid}"]
    run_jobs()
    assert {f"portfolio:{pid}", "instrument:UPP"} <= stored(db_session)

    tid = created.json()["transaction"]["id"]
    client.put(f"/api/portfolios/{pid}/transactions/{tid}", json={**buy, "units": 5})
    assert series_jobs(queue_connector) == ["instrument:UPP", f"portfolio:{pid}"]
    run_jobs()

    client.delete(f"/api/portfolios/{pid}/transactions/{tid}")
    assert series_jobs(queue_connector) == [f"portfolio:{pid}"]


def test_the_refresh_is_queued_after_the_commit(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    events: list[str] = []
    commit = db_session.commit

    def recording_commit() -> None:
        commit()
        events.append("commit")

    monkeypatch.setattr(db_session, "commit", recording_commit)
    monkeypatch.setattr(tasks, "queue_vigor_refresh", lambda refs: events.append("queue"))

    assert client.post("/api/baskets", json={"name": "Mine"}).status_code == 201
    assert events == ["commit", "queue"]


def test_a_failing_queue_doesnt_fail_the_write(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def unreachable(**kwargs):
        raise ConnectionError("queue unreachable")

    monkeypatch.setattr(tasks.refresh_vigor_series, "configure", unreachable)

    with caplog.at_level(logging.ERROR, logger="asistrader.tasks"):
        created = client.post("/api/baskets", json={"name": "Mine"})

    assert created.status_code == 201, created.text
    assert db_session.get(Basket, created.json()["id"]) is not None
    assert "Couldn't queue a Vigor history refresh of basket:" in caplog.text


# --- Maintenance --------------------------------------------------------------


def test_retry_stalled_jobs_requeues_jobs_of_dead_workers(queue_connector: InMemoryConnector) -> None:
    async def scenario() -> int:
        async with queue_app.open_async():
            job_id = await tasks.prune_finished_jobs.defer_async(timestamp=0)
            queue_connector.jobs[job_id]["status"] = "doing"
            queue_connector.jobs[job_id]["worker_id"] = 999  # a worker with no heartbeat
            return await tasks.retry_stalled_jobs(timestamp=0)

    assert asyncio.run(scenario()) == 1
    assert [job["status"] for job in queue_connector.jobs.values()] == ["todo"]
