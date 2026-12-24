"""The Reveal (#155, `simulation.reveal`): a Simulation reaching its Horizon
is scored by a job on the `simulation` queue, against the Benchmark, the
equal-weight universe and the top instruments by Vigor, all filled under
the Player's rules; only then is anything it hid disclosed.

A hand-built market (EUR Simulation, 1 USD = 0.8 EUR after the start date
DAY), every instrument filling on NEXT:

  * ACME (USD): opens at 30 on NEXT, closes at 33, then 36 (stored; it
    split 2-for-1 in 2021, so it traded at 60, 66, 72);
  * EURO (EUR): opens at 30 on NEXT, closes at 31, and pays a 1 EUR
    dividend going ex on EX_DAY, when its close drops to 30: no change in
    total return, a loss in price;
  * WIDGET (USD): opens at 10, closes at 10, then 9;
  * ^GSPC (the Benchmark, USD): opens at 2900, closes at 2950, then 3000.
"""

import asyncio
import json
import random
import re
from collections.abc import Iterator
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from procrastinate.testing import InMemoryConnector
from sqlalchemy.orm import Session

from asistrader import tasks
from asistrader.auth.dependencies import Player
from asistrader.market_data import wiring
from asistrader.market_data.bars import Bar
from asistrader.market_data.bars.fake import FakeBars
from asistrader.market_data.fx.fake import FakeFx
from asistrader.market_data.splits.fake import FakeSplits
from asistrader.models.db import (
    ApiKey,
    ApiKeyScope,
    Benchmark,
    Simulation,
    SimulationInstrument,
    SimulationMode,
    SimulationReveal,
    SimulationStatus,
    Ticker,
    User,
)
from asistrader.queue import DEFAULT_RETRY
from asistrader.queue import app as queue_app
from asistrader.services.vigor.score import Vigor
from asistrader.services.vigor.service import SeriesVigor
from asistrader.simulation import reveal, service
from asistrader.simulation.engine.reveal import METHOD_VERSION
from asistrader.simulation.service import choose_start_date, overlaps

ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
TODAY = date.today()
DAY = date(2019, 6, 3)
NEXT = date(2019, 6, 4)
FEE = 0.001


def weekdays(start: date, end: date) -> list[date]:
    out, day = [], start
    while day <= end:
        if day.weekday() < 5:
            out.append(day)
        day += timedelta(days=1)
    return out


DAYS = weekdays(date(2015, 1, 1), TODAY)
AHEAD = [d for d in DAYS if DAY < d <= date(2019, 9, 3)]
EX_DAY = AHEAD[10]
SYMBOLS = ("ACME", "EURO", "WIDGET", "^GSPC")
AFTER = {"ACME": (30.0, 33.0, 36.0), "EURO": (30.0, 31.0, 31.0), "WIDGET": (10.0, 10.0, 9.0), "^GSPC": (2900.0, 2950.0, 3000.0)}
#: Vigor on DAY, as the (stubbed) Vigor service answers.
VIGOR = {"WIDGET": 90.0, "ACME": 50.0, "EURO": 10.0}


def before(symbol: str, i: int) -> float:
    start, growth = {"ACME": (20.0, 0.0004), "EURO": (25.0, 0.0002), "WIDGET": (9.0, 0.0003), "^GSPC": (2000.0, 0.0003)}[
        symbol
    ]
    return start * (1 + growth * i) + (start * 0.02 if i % 6 < 3 else -start * 0.02)


def bar(symbol: str, i: int, d: date) -> Bar:
    if d <= DAY:
        o = c = before(symbol, i)
    else:
        o, first, later = AFTER[symbol]
        c = first if d == NEXT else later
        if d != NEXT:
            o = c
    if symbol == "EURO" and d >= EX_DAY:
        o = c = 30.0
    adj = c * (30 / 31) if symbol == "EURO" and d < EX_DAY else c
    return Bar(d, o, max(o, c), min(o, c), c, adj, 1.0)


@pytest.fixture
def market() -> Iterator[FakeBars]:
    bars, fx, splits = FakeBars(), FakeFx(), FakeSplits()
    for symbol in SYMBOLS:
        bars.add_bars(symbol, [bar(symbol, i, d) for i, d in enumerate(DAYS)])
    for d in DAYS:
        fx.set_rate("EUR", d, 1.2 if d <= DAY else 1.25)
    splits.add_split("ACME", date(2021, 6, 1), 2)
    previous = wiring.install(
        replace(wiring.current(), bars=wiring.shared(bars), fx=wiring.shared(fx), splits=wiring.shared(splits))
    )
    yield bars
    wiring.install(previous)


@pytest.fixture(autouse=True)
def universe(db_session: Session, market) -> None:
    db_session.add_all(
        [
            Ticker(symbol="ACME", name="Acme Corp", currency="USD"),
            Ticker(symbol="EURO", name="Euro Widgets SE", currency="EUR"),
            Ticker(symbol="WIDGET", name="Widget Inc", currency="USD"),
            Benchmark(symbol="^GSPC", name="S&P 500", currency="USD"),
        ]
    )
    db_session.commit()


@pytest.fixture(autouse=True)
def vigor(monkeypatch: pytest.MonkeyPatch) -> list[tuple[tuple[str, ...], date]]:
    """Vigor on the start date, stubbed: what was asked is recorded."""
    asked: list[tuple[tuple[str, ...], date]] = []

    def instrument_vigor(bars, symbols, as_of=None):
        asked.append((tuple(symbols), as_of))
        return {s.upper(): SeriesVigor(as_of, Vigor(VIGOR.get(s.upper()), ())) for s in symbols}

    monkeypatch.setattr(reveal, "instrument_vigor", instrument_vigor)
    return asked


@pytest.fixture
def run_jobs(queue_connector: InMemoryConnector, db_session: Session, monkeypatch: pytest.MonkeyPatch):
    """Run the queued Simulation jobs, as the `simulation` worker would."""
    monkeypatch.setattr(queue_app.periodic_registry, "periodic_tasks", {})

    def run() -> None:
        asyncio.run(
            queue_app.run_worker_async(
                queues=[tasks.SIMULATION_QUEUE], wait=False, install_signal_handlers=False, listen_notify=False
            )
        )
        db_session.expire_all()

    return run


def start(client: TestClient, headers: dict[str, str], **settings) -> dict:
    body = {"mode": "named", "horizon_months": 3, "start_date": DAY.isoformat(), "currency": "EUR", **settings}
    response = client.post("/api/simulations", json=body, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def start_blind(client: TestClient, headers: dict[str, str], db: Session) -> dict:
    created = start(client, headers, mode="blind", start_date=None)
    simulation = db.get(Simulation, created["id"])
    simulation.start_date = simulation.simulation_date = DAY
    for tx in simulation.portfolio.transactions:
        tx.date = DAY
    db.commit()
    tasks.queue_simulation_radar(DAY, "EUR")
    return created


def url(simulation: dict, path: str = "") -> str:
    return f"/api/simulations/{simulation['id']}{path}"


def buy(client: TestClient, headers: dict[str, str], simulation: dict, instrument: str, amount: float) -> None:
    response = client.post(
        url(simulation, "/orders"),
        json={"side": "buy", "instrument": instrument, "amount": amount, "rationale": f"Buy {instrument}"},
        headers=headers,
    )
    assert response.status_code == 201, response.text


def to_horizon(client: TestClient, headers: dict[str, str], simulation: dict) -> dict:
    response = client.post(url(simulation, "/advance"), json={"sessions": len(AHEAD)}, headers=headers)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "revealing"
    return response.json()


def get_reveal(client: TestClient, headers: dict[str, str], simulation: dict):
    return client.get(url(simulation, "/reveal"), headers=headers)


def reveal_jobs(connector: InMemoryConnector) -> list[dict]:
    return [
        j["args"]
        for j in connector.jobs.values()
        if j["task_name"] == "asistrader.tasks.compute_simulation_reveal" and j["status"] == "todo"
    ]


def baselines(body: dict) -> dict[str, dict]:
    return {b["kind"]: b for b in body["baselines"]}


def strings(value) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for k, v in value.items():
            yield k
            yield from strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from strings(v)


# Expected scores (see the module docstring). Baselines put 10,000 EUR, fee
# included, at the next session's open.
INVESTED = 10_000 / (1 + FEE)
BENCHMARK_RETURN = INVESTED * 3000 / 2900 / 10_000 - 1
#: ACME 36 / 30, EURO 31 / 30 (its dividend reinvested after), WIDGET 9 / 10.
UNIVERSE_RETURN = INVESTED / 3 * (36 / 30 + 31 / 30 + 9 / 10) / 10_000 - 1
TOP_TWO_RETURN = INVESTED / 2 * (9 / 10 + 36 / 30) / 10_000 - 1


# --- Scoring -----------------------------------------------------------------


def test_reaching_the_horizon_queues_the_reveal_which_stores_the_scores(
    client: TestClient, auth_headers: dict[str, str], run_jobs, queue_connector: InMemoryConnector, db_session: Session, vigor
) -> None:
    created = start(client, auth_headers)
    run_jobs()
    # 20 ACME at 60 USD (48 EUR, 48.048 with the fee) and 100 EURO at 30.03.
    buy(client, auth_headers, created, "ACME", 1000)
    buy(client, auth_headers, created, "EURO", 3003)

    to_horizon(client, auth_headers, created)
    assert reveal_jobs(queue_connector) == [{"simulation_id": created["id"]}]
    assert get_reveal(client, auth_headers, created).json()["status"] == "pending"
    run_jobs()

    assert db_session.get(Simulation, created["id"]).status is SimulationStatus.REVEALED
    assert db_session.get(SimulationReveal, created["id"]) is not None
    body = get_reveal(client, auth_headers, created).json()
    assert body["status"] == "ready" and body["scored_on"] == "total_return"
    assert any("today's survivors" in s for s in body["statements"])
    assert (body["start_date"], body["end_date"]) == (DAY.isoformat(), AHEAD[-1].isoformat())
    assert [s["date"] for s in body["sessions"]] == [d.isoformat() for d in [DAY, *AHEAD]]
    assert [s["session"] for s in body["sessions"]] == list(range(len(AHEAD) + 1))

    # Cash 10,000 - 960.96 - 3003. ACME ends at 72 USD (57.6 EUR) a unit.
    # EURO: from its fill price (30) to NEXT's close (31) raw, then total
    # return, which its dividend leaves flat although its close fell to 30.
    cash = 10_000 - 960.96 - 3003
    player = body["player"]
    assert player["index"][0] == 100
    assert player["index"][1] == pytest.approx((cash + 20 * 66 * 0.8 + 100 * 31) / 100)
    assert player["total_return"] == pytest.approx((cash + 20 * 72 * 0.8 + 100 * 31) / 10_000 - 1)
    assert player["index"][-1] == pytest.approx(100 * (1 + player["total_return"]))
    assert len(player["index"]) == len(body["sessions"])

    scores = baselines(body)
    assert (scores["benchmark"]["members"], scores["benchmark"]["measure"]) == (["^GSPC"], "price_return")
    assert scores["benchmark"]["score"]["total_return"] == pytest.approx(BENCHMARK_RETURN)
    assert scores["equal_weight_universe"]["members"] == scores["equal_weight_universe"]["filled"] == ["ACME", "EURO", "WIDGET"]
    assert scores["equal_weight_universe"]["score"]["total_return"] == pytest.approx(UNIVERSE_RETURN)
    # The Player bought 2 instruments: the top 2 by Vigor on the start date.
    assert scores["top_vigor"]["applicable"] and scores["top_vigor"]["members"] == ["WIDGET", "ACME"]
    assert scores["top_vigor"]["score"]["total_return"] == pytest.approx(TOP_TWO_RETURN)
    assert vigor == [(("ACME", "EURO", "WIDGET"), DAY)]
    assert (body["instruments_bought"], body["method_version"]) == (2, METHOD_VERSION)
    assert scores["equal_weight_universe"]["measure"] == scores["top_vigor"]["measure"] == "total_return"
    assert any(s.startswith("Benchmark: price return") for s in body["statements"])
    row = db_session.get(SimulationReveal, created["id"])
    assert (row.method_version, row.instruments_bought, row.failure) == (METHOD_VERSION, 2, None)
    for b in scores.values():
        assert b["excess_return"] == pytest.approx(player["total_return"] - b["score"]["total_return"])
        assert b["score"]["index"][0] == 100 and len(b["score"]["index"]) == len(body["sessions"])

    # Revealed once: running again changes nothing.
    assert tasks.run_simulation_reveal(created["id"]) is False


def test_a_player_who_bought_nothing_has_no_top_vigor_baseline(
    client: TestClient, auth_headers: dict[str, str], run_jobs, vigor
) -> None:
    created = start(client, auth_headers)
    to_horizon(client, auth_headers, created)
    run_jobs()

    body = get_reveal(client, auth_headers, created).json()

    assert body["player"]["total_return"] == 0 and set(body["player"]["index"]) == {100}
    top = baselines(body)["top_vigor"]
    assert top == {
        "kind": "top_vigor",
        "measure": "total_return",
        "applicable": False,
        "members": [],
        "filled": [],
        "score": None,
        "excess_return": None,
    }
    assert body["instruments_bought"] == 0
    assert baselines(body)["benchmark"]["excess_return"] == pytest.approx(-BENCHMARK_RETURN)
    assert vigor == []


def test_baselines_are_filled_under_the_players_rules(
    client: TestClient, auth_headers: dict[str, str], run_jobs, db_session: Session
) -> None:
    """A Blind Player (fractional units, like the baselines) who buys the
    equal-weight universe on the start date scores what that baseline
    scores: same session, same open, same fee, same capital."""
    created = start_blind(client, auth_headers, db_session)
    run_jobs()
    cards = client.get(url(created, "/radar"), headers=auth_headers).json()["instruments"]
    assert len(cards) == 3
    for card in cards:
        buy(client, auth_headers, created, card["id"], 10_000 / 3 - 0.005)
    to_horizon(client, auth_headers, created)
    run_jobs()

    body = get_reveal(client, auth_headers, created).json()

    universe = baselines(body)["equal_weight_universe"]
    assert body["player"]["index"] == pytest.approx(universe["score"]["index"], abs=1e-4)
    assert universe["excess_return"] == pytest.approx(0, abs=1e-6)
    assert body["player"]["total_return"] == pytest.approx(UNIVERSE_RETURN, abs=1e-6)


# --- Disclosure --------------------------------------------------------------


def test_nothing_is_disclosed_before_the_reveal(
    client: TestClient, auth_headers: dict[str, str], run_jobs, db_session: Session, queue_connector: InMemoryConnector
) -> None:
    created = start_blind(client, auth_headers, db_session)
    run_jobs()
    card = client.get(url(created, "/radar"), headers=auth_headers).json()["instruments"][0]["id"]
    buy(client, auth_headers, created, card, 1000)

    active = get_reveal(client, auth_headers, created)
    assert active.status_code == 409

    to_horizon(client, auth_headers, created)
    queue_connector.jobs.clear()
    pending = get_reveal(client, auth_headers, created)
    assert pending.status_code == 200
    body = pending.json()
    assert body["status"] == "pending"
    assert (body["sessions"], body["instruments"], body["orders"], body["baselines"]) == ([], [], [], [])
    assert body["player"] is None and body["benchmark"] is None and body["start_date"] is None
    assert ISO_DATE.search(pending.text) is None
    assert {"ACME", "EURO", "WIDGET", "^GSPC", "Acme Corp"}.isdisjoint(strings(body))
    # Reading a pending Reveal queues it again, in case its job was lost.
    assert reveal_jobs(queue_connector) == [{"simulation_id": created["id"]}]


def test_a_blind_reveal_maps_aliases_to_instruments_and_sessions_to_dates(
    client: TestClient, auth_headers: dict[str, str], run_jobs, db_session: Session
) -> None:
    created = start_blind(client, auth_headers, db_session)
    run_jobs()
    cards = client.get(url(created, "/radar"), headers=auth_headers).json()["instruments"]
    buy(client, auth_headers, created, cards[0]["id"], 1000)
    to_horizon(client, auth_headers, created)
    run_jobs()

    body = get_reveal(client, auth_headers, created).json()

    rows = {
        f"Instrument {r.alias}": r.symbol
        for r in db_session.query(SimulationInstrument).filter_by(simulation_id=created["id"], kind="instrument")
    }
    assert {i["alias"]: i["symbol"] for i in body["instruments"]} == rows
    assert set(rows) == {c["id"] for c in cards}
    names = {"ACME": "Acme Corp", "EURO": "Euro Widgets SE", "WIDGET": "Widget Inc"}
    assert all(i["name"] == names[i["symbol"]] for i in body["instruments"])
    assert body["benchmark"] == {"alias": "Benchmark A", "symbol": "^GSPC", "name": "S&P 500"}
    assert body["sessions"][0] == {"session": 0, "date": DAY.isoformat()}
    assert body["sessions"][-1] == {"session": len(AHEAD), "date": AHEAD[-1].isoformat()}
    [order] = body["orders"]
    assert order["instrument"]["alias"] == cards[0]["id"]
    assert order["instrument"]["symbol"] == rows[cards[0]["id"]]
    assert (order["placed_session"], order["placed_date"], order["filled_date"]) == (0, DAY.isoformat(), NEXT.isoformat())
    assert order["rationale"] == f"Buy {cards[0]['id']}" and order["total"] == pytest.approx(1000)
    # Real prices: the fill's open as traded, in EUR.
    opens = {"ACME": 60 * 0.8, "EURO": 30.0, "WIDGET": 10 * 0.8}
    assert order["price"] == pytest.approx(opens[order["instrument"]["symbol"]])
    # The other reads stay as the Player saw them; the Reveal holds the keys.
    portfolio = client.get(url(created, "/portfolio"), headers=auth_headers).text
    assert ISO_DATE.search(portfolio) is None and "ACME" not in portfolio


def test_another_players_reveal_is_not_found(
    client: TestClient, auth_headers: dict[str, str], db_session: Session, run_jobs
) -> None:
    created = start(client, auth_headers)
    to_horizon(client, auth_headers, created)
    run_jobs()
    key = client.post("/api/api-keys", json={"name": "Claude"}, headers=auth_headers).json()["key"]

    assert get_reveal(client, {"Authorization": f"Bearer {key}"}, created).status_code == 404


# --- Integrity ---------------------------------------------------------------


def test_a_simulation_left_running_rides_to_its_horizon_and_is_revealed(
    client: TestClient,
    auth_headers: dict[str, str],
    run_jobs,
    db_session: Session,
    queue_connector: InMemoryConnector,
) -> None:
    stale = start(client, auth_headers)
    fresh = start(client, auth_headers)
    run_jobs()
    buy(client, auth_headers, stale, "ACME", 1000)
    # Started 3 months and a day ago: its Horizon has passed in calendar time.
    db_session.get(Simulation, stale["id"]).created_at = datetime.now(timezone.utc) - timedelta(days=93)
    db_session.get(Simulation, fresh["id"]).created_at = datetime.now(timezone.utc) - timedelta(days=80)
    db_session.commit()
    queue_connector.jobs.clear()

    assert tasks.run_stale_simulations(TODAY) == 1

    db_session.expire_all()
    simulation = db_session.get(Simulation, stale["id"])
    assert simulation.status is SimulationStatus.REVEALING
    assert simulation.simulation_date == AHEAD[-1]
    # Its pending order filled at the next session; its Holdings rode on.
    [order] = simulation.orders
    assert (order.status.value, order.filled_on) == ("filled", NEXT)
    assert db_session.get(Simulation, fresh["id"]).status is SimulationStatus.ACTIVE
    assert reveal_jobs(queue_connector) == [{"simulation_id": stale["id"]}]

    run_jobs()
    assert db_session.get(Simulation, stale["id"]).status is SimulationStatus.REVEALED
    body = get_reveal(client, auth_headers, stale).json()
    cash = 10_000 - 960.96
    assert body["player"]["total_return"] == pytest.approx((cash + 20 * 72 * 0.8) / 10_000 - 1)
    # Nothing left to ride or reveal.
    assert tasks.run_stale_simulations(TODAY) == 0


def test_the_daily_run_queues_a_reveal_whose_job_was_lost(
    client: TestClient, auth_headers: dict[str, str], queue_connector: InMemoryConnector
) -> None:
    created = start(client, auth_headers)
    to_horizon(client, auth_headers, created)
    queue_connector.jobs.clear()

    tasks.run_stale_simulations(TODAY)

    assert reveal_jobs(queue_connector) == [{"simulation_id": created["id"]}]


def test_a_window_overlapping_a_revealed_one_is_never_a_random_start(market: FakeBars) -> None:
    candidates = ["ACME", "EURO", "WIDGET"]
    revealed = [(date(2016, 6, 1), date(2016, 9, 1))]
    # 3-month windows starting from 2016-03-01 to 2016-09-01 overlap it.
    assert overlaps(date(2016, 3, 1), 3, revealed) and overlaps(date(2016, 9, 1), 3, revealed)
    assert not overlaps(date(2016, 2, 29), 3, revealed) and not overlaps(date(2016, 9, 2), 3, revealed)
    assert overlaps(date(2016, 2, 1), 12, revealed)

    for seed in range(30):
        chosen = choose_start_date(market, "^GSPC", candidates, 3, date(2017, 3, 30), random.Random(seed), revealed=revealed)
        assert not date(2016, 3, 1) <= chosen <= date(2016, 9, 1)


def test_windows_revealed_to_a_player_are_never_a_new_random_start(
    db_session: Session, sample_user: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    key = ApiKey(user_id=sample_user.id, name="Claude", key_hash="h", scope=ApiKeyScope.SIMULATION)
    db_session.add(key)
    db_session.commit()

    def simulation(day: date, status: SimulationStatus, api_key_id: int | None = None, horizon: int = 3) -> None:
        db_session.add(
            Simulation(
                user_id=sample_user.id,
                api_key_id=api_key_id,
                mode=SimulationMode.BLIND,
                status=status,
                horizon_months=horizon,
                benchmark="^GSPC",
                currency="EUR",
                capital=10_000,
                fee=Decimal("0.001"),
                start_date=day,
                simulation_date=day,
            )
        )

    simulation(date(2018, 1, 2), SimulationStatus.REVEALED, horizon=6)
    simulation(date(2018, 2, 1), SimulationStatus.REVEALED, key.id)
    simulation(date(2018, 3, 1), SimulationStatus.REVEALING)
    simulation(date(2018, 4, 2), SimulationStatus.REVEAL_FAILED)
    simulation(date(2018, 5, 1), SimulationStatus.ACTIVE)
    db_session.commit()
    user, agent = Player(user=sample_user), Player(user=sample_user, api_key=key)

    # The user can read their agents' Reveals; an agent only its own.
    assert sorted(reveal.revealed_windows(db_session, user)) == [
        (date(2018, 1, 2), date(2018, 7, 2)),
        (date(2018, 2, 1), date(2018, 5, 1)),
    ]
    assert reveal.revealed_windows(db_session, agent) == [(date(2018, 2, 1), date(2018, 5, 1))]

    asked: list = []

    def choose(*args, revealed=(), **kwargs):
        asked.append(list(revealed))
        return DAY

    monkeypatch.setattr(service, "choose_start_date", choose)
    service.start_simulation(db_session, agent, service.SimulationSettings(mode=SimulationMode.BLIND, horizon_months=3))
    assert asked == [[(date(2018, 2, 1), date(2018, 5, 1))]]


# --- No eternal `revealing` ----------------------------------------------------


def test_the_players_fills_carry_its_reveal_through_missing_bars(
    client: TestClient, auth_headers: dict[str, str], run_jobs, market: FakeBars
) -> None:
    created = start(client, auth_headers)
    run_jobs()
    buy(client, auth_headers, created, "ACME", 1000)
    to_horizon(client, auth_headers, created)
    # ACME's bars after the start date are gone (a restatement, a delisting).
    for d in AHEAD:
        market._bars["ACME"].pop(d)
    run_jobs()

    body = get_reveal(client, auth_headers, created).json()

    # Valued at its fill price (48 EUR) from then on, never at 0.
    assert body["status"] == "ready"
    assert body["player"]["total_return"] == pytest.approx((10_000 - 960.96 + 20 * 48) / 10_000 - 1)


def test_a_reveal_that_fails_its_last_attempt_fails_for_good(
    client: TestClient,
    auth_headers: dict[str, str],
    db_session: Session,
    queue_connector: InMemoryConnector,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    created = start(client, auth_headers)
    to_horizon(client, auth_headers, created)

    def broken(db, simulation):
        raise RuntimeError("Tickbase restated ACME on 2019-06-04")

    monkeypatch.setattr(reveal, "compute", broken)
    # Earlier attempts raise, so the job retries.
    with pytest.raises(RuntimeError):
        asyncio.run(tasks.compute_simulation_reveal(SimpleNamespace(job=SimpleNamespace(attempts=0)), simulation_id=created["id"]))
    db_session.expire_all()
    assert db_session.get(Simulation, created["id"]).status is SimulationStatus.REVEALING

    last = SimpleNamespace(job=SimpleNamespace(attempts=DEFAULT_RETRY.max_attempts))
    assert asyncio.run(tasks.compute_simulation_reveal(last, simulation_id=created["id"])) is False

    db_session.expire_all()
    assert db_session.get(Simulation, created["id"]).status is SimulationStatus.REVEAL_FAILED
    row = db_session.get(SimulationReveal, created["id"])
    assert (row.scores, row.failure) == (None, "RuntimeError: Tickbase restated ACME on 2019-06-04")
    body = get_reveal(client, auth_headers, created).json()
    assert (body["status"], body["failure"], body["player"]) == ("failed", row.failure, None)
    assert client.get(url(created), headers=auth_headers).json()["status"] == "reveal_failed"
    # Never queued again: not by reading it, not by the daily run.
    queue_connector.jobs.clear()
    get_reveal(client, auth_headers, created)
    tasks.run_stale_simulations(TODAY)
    assert reveal_jobs(queue_connector) == []


def test_a_blind_reveals_failure_is_told_generically(
    client: TestClient, auth_headers: dict[str, str], db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    created = start_blind(client, auth_headers, db_session)
    to_horizon(client, auth_headers, created)

    reveal.mark_failed(db_session, created["id"], "No bars for ACME after 2019-06-04")

    body = get_reveal(client, auth_headers, created)
    assert body.json()["status"] == "failed" and "ACME" not in body.text and ISO_DATE.search(body.text) is None
