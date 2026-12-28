"""Selection Rules and Backtests (#159): a rule's Backtest runs on the
`simulation` worker, rebalancing to its Preset's top N on every rebalance
date, then is revealed like any Simulation and recorded under the rule.

A hand-built USD market, prices linear in the session index k (0 on START),
opens equal to closes:

  * AAA rises 3 a session until SWITCH, then falls 3;
  * BBB rises 2 a session throughout;
  * CCC falls 1 a session until SWITCH, then rises 4;
  * DDD falls 2 a session throughout;
  * ^GSPC rises.

The rule's Preset keeps rising instruments (50-session trend up) sorted by
their 50-session slope, steepest first; N = 2, rebalanced every 5 sessions.
So it starts in AAA and BBB; after SWITCH, once CCC's slope overtakes AAA's,
it sells AAA and buys CCC, and holds BBB and CCC to the Horizon. DDD never
passes the filter.
"""

import asyncio
import math
from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import date, timedelta
from decimal import ROUND_DOWN, Decimal

import pytest
from fastapi.testclient import TestClient
from procrastinate.testing import InMemoryConnector
from sqlalchemy import select
from sqlalchemy.orm import Session

from asistrader import tasks
from asistrader.market_data import wiring
from asistrader.market_data.bars import Bar
from asistrader.market_data.bars.fake import FakeBars
from asistrader.market_data.fx.fake import FakeFx
from asistrader.market_data.splits.fake import FakeSplits
from asistrader.models.db import (
    Benchmark,
    RadarPreset,
    SelectionRule,
    Simulation,
    SimulationBacktest,
    SimulationOrderSide,
    SimulationOrderStatus,
    SimulationRadar,
    SimulationStatus,
    Ticker,
    User,
)
from asistrader.queue import DEFAULT_RETRY
from asistrader.queue import app as queue_app
from asistrader.services.vigor.score import Vigor
from asistrader.services.vigor.service import SeriesVigor
from asistrader.simulation import backtest, radar_store, reveal
from asistrader.simulation.calendar import horizon_date

START = date(2019, 6, 3)
FEE = Decimal("0.001")
SWITCH = 10
#: Vigor on START, as the (stubbed) Vigor service answers.
VIGOR = {"DDD": 90.0, "CCC": 80.0, "BBB": 10.0, "AAA": 5.0}


def weekdays(start: date, end: date) -> list[date]:
    out, day = [], start
    while day <= end:
        if day.weekday() < 5:
            out.append(day)
        day += timedelta(days=1)
    return out


DAYS = weekdays(date(2018, 1, 1), date(2020, 12, 31))
K0 = DAYS.index(START)
HORIZON = horizon_date(START, 3)
SESSIONS = [d for d in DAYS if START <= d <= HORIZON]


def price(symbol: str, day: date) -> float:
    k = DAYS.index(day) - K0
    before, after = min(k, SWITCH), max(k - SWITCH, 0)
    return {
        "AAA": 1000 + 3 * before - 3 * after,
        "BBB": 1000 + 2 * k,
        "CCC": 1000 - before + 4 * after,
        "DDD": 1000 - 2 * k,
        "^GSPC": 3000 + k,
    }[symbol]


SYMBOLS = ("AAA", "BBB", "CCC", "DDD", "^GSPC")
RISING = {"ticker": {"trendSign": "up"}, "sort": {"key": "lrSlope50", "dir": "desc"}}


@pytest.fixture(autouse=True)
def market() -> Iterator[FakeBars]:
    bars, fx, splits = FakeBars(), FakeFx(), FakeSplits()
    for symbol in SYMBOLS:
        bars.add_bars(symbol, [Bar(d, price(symbol, d), price(symbol, d), price(symbol, d), price(symbol, d), price(symbol, d), 1.0) for d in DAYS])
    for d in DAYS:
        fx.set_rate("EUR", d, 1.2)
    previous = wiring.install(
        replace(wiring.current(), bars=wiring.shared(bars), fx=wiring.shared(fx), splits=wiring.shared(splits))
    )
    yield bars
    wiring.install(previous)


@pytest.fixture(autouse=True)
def universe(db_session: Session, sample_user: User) -> None:
    db_session.add_all(
        [
            *(Ticker(symbol=s, name=f"{s} Inc", currency="USD") for s in SYMBOLS if s != "^GSPC"),
            Benchmark(symbol="^GSPC", name="S&P 500", currency="USD"),
            RadarPreset(id=1, user_id=sample_user.id, name="Rising", config=RISING),
            RadarPreset(id=2, user_id=sample_user.id, name="My open trades", config={"ticker": {"activity": "hasOpen"}}),
            RadarPreset(id=3, user_id=sample_user.id, name="By closest TP", config={"sort": {"key": "closestToTP"}}),
            RadarPreset(id=4, user_id=sample_user.id, name="Flat", config={"flatView": True}),
        ]
    )
    db_session.commit()


@pytest.fixture(autouse=True)
def vigor(monkeypatch: pytest.MonkeyPatch) -> None:
    def instrument_vigor(bars, symbols, as_of=None):
        return {s.upper(): SeriesVigor(as_of, Vigor(VIGOR.get(s.upper()), ())) for s in symbols}

    monkeypatch.setattr(reveal, "instrument_vigor", instrument_vigor)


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


def create_rule(client: TestClient, headers: dict, **body) -> dict:
    response = client.post(
        "/api/selection-rules",
        json={"name": "Steepest two", "preset_id": 1, "top_n": 2, "rebalance_sessions": 5, **body},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def start_backtest(client: TestClient, headers: dict, rule: dict, **body):
    return client.post(
        f"/api/selection-rules/{rule['id']}/backtests",
        json={"start_date": START.isoformat(), "horizon_months": 3, "currency": "USD", "capital": 10000, **body},
        headers=headers,
    )


def step_jobs(connector: InMemoryConnector) -> list[dict]:
    return [
        j["args"]
        for j in connector.jobs.values()
        if j["task_name"] == "asistrader.tasks.backtest_step" and j["status"] == "todo"
    ]


def units_for(amount: Decimal, open_price: float) -> Decimal:
    """What a Backtest's Buy of `amount` gets: fractional units, like the baselines."""
    return (amount / (Decimal(str(open_price)) * (1 + FEE))).quantize(Decimal("1e-10"), rounding=ROUND_DOWN)


# --- Selection Rules -------------------------------------------------------------


def test_a_user_creates_edits_lists_and_deletes_selection_rules(client: TestClient, auth_headers: dict) -> None:
    rule = create_rule(client, auth_headers)
    assert (rule["name"], rule["preset_name"], rule["top_n"], rule["rebalance_sessions"], rule["problem"]) == (
        "Steepest two",
        "Rising",
        2,
        5,
        None,
    )

    response = client.put(
        f"/api/selection-rules/{rule['id']}",
        json={"name": "Steepest three", "preset_id": 1, "top_n": 3, "rebalance_sessions": 10},
        headers=auth_headers,
    )
    assert response.status_code == 200, response.text
    assert (response.json()["name"], response.json()["top_n"], response.json()["rebalance_sessions"]) == (
        "Steepest three",
        3,
        10,
    )
    assert [r["name"] for r in client.get("/api/selection-rules", headers=auth_headers).json()["rules"]] == [
        "Steepest three"
    ]
    # A name in use is refused.
    other = create_rule(client, auth_headers, name="Other")
    response = client.put(
        f"/api/selection-rules/{other['id']}",
        json={"name": "Steepest three", "preset_id": 1, "top_n": 3, "rebalance_sessions": 10},
        headers=auth_headers,
    )
    assert response.status_code == 409

    assert client.delete(f"/api/selection-rules/{rule['id']}", headers=auth_headers).status_code == 204
    assert [r["name"] for r in client.get("/api/selection-rules", headers=auth_headers).json()["rules"]] == ["Other"]
    assert client.delete(f"/api/selection-rules/{rule['id']}", headers=auth_headers).status_code == 404
    # Its name is free again.
    create_rule(client, auth_headers, name="Steepest three")


@pytest.mark.parametrize(
    "body",
    [
        {"top_n": 0},
        {"top_n": 51},
        {"rebalance_sessions": 4},
        {"name": " "},
        {"preset_id": 99},
    ],
)
def test_a_rule_outside_the_rules_is_refused(client: TestClient, auth_headers: dict, body: dict) -> None:
    response = client.post(
        "/api/selection-rules",
        json={"name": "R", "preset_id": 1, "top_n": 2, "rebalance_sessions": 5, **body},
        headers=auth_headers,
    )
    assert response.status_code == 422


@pytest.mark.parametrize(
    "preset_id, setting",
    [(2, "ticker.activity"), (3, "sort.key"), (4, "flatView")],
)
def test_a_preset_with_trade_settings_is_refused(
    client: TestClient, auth_headers: dict, preset_id: int, setting: str
) -> None:
    """A trade filter, a trade sort key (the first N names alphabetically)
    and the flat view (a list of Trades) all mean something else on a past
    date."""
    response = client.post(
        "/api/selection-rules",
        json={"name": "R", "preset_id": preset_id, "top_n": 2, "rebalance_sessions": 5},
        headers=auth_headers,
    )
    assert response.status_code == 422
    assert setting in response.json()["detail"]


@pytest.mark.parametrize("config, setting", [({"sort": {"key": "oldestOpenAge"}}, "sort.key"), ({"flatView": True}, "flatView")])
def test_a_preset_edited_to_use_a_trade_sort_or_the_flat_view_stops_its_rule(
    client: TestClient, auth_headers: dict, db_session: Session, config: dict, setting: str
) -> None:
    rule = create_rule(client, auth_headers)
    db_session.get(RadarPreset, 1).config = config
    db_session.commit()

    assert setting in client.get("/api/selection-rules", headers=auth_headers).json()["rules"][0]["problem"]
    response = start_backtest(client, auth_headers, rule)
    assert response.status_code == 422 and setting in response.json()["detail"]


def test_a_preset_edited_to_filter_on_trades_stops_its_rule(
    client: TestClient, auth_headers: dict, db_session: Session, queue_connector: InMemoryConnector
) -> None:
    rule = create_rule(client, auth_headers)
    db_session.get(RadarPreset, 1).config = {"trade": {"status": "open"}}
    db_session.commit()

    listed = client.get("/api/selection-rules", headers=auth_headers).json()["rules"][0]
    assert "trade.status" in listed["problem"]
    response = start_backtest(client, auth_headers, rule)
    assert response.status_code == 422 and "trade.status" in response.json()["detail"]
    assert db_session.scalars(select(Simulation)).all() == []
    assert step_jobs(queue_connector) == []


def test_rules_are_a_sessions_not_an_api_keys(client: TestClient) -> None:
    assert client.get("/api/selection-rules").status_code in (401, 403)


# --- Backtests -------------------------------------------------------------------


def test_a_backtest_rebalances_to_the_presets_top_n_and_is_revealed(
    client: TestClient, auth_headers: dict, db_session: Session, queue_connector: InMemoryConnector, run_jobs
) -> None:
    rule = create_rule(client, auth_headers)
    response = start_backtest(client, auth_headers, rule)
    assert response.status_code == 201, response.text
    created = response.json()
    # Queued, not run: starting never waits on the Backtest.
    assert created["status"] == "active" and created["mode"] == "named"
    assert created["player"] == {
        "kind": "selection_rule",
        "api_key_id": None,
        "selection_rule_id": rule["id"],
        "name": "Steepest two",
    }
    assert created["backtest"] == {"preset_name": "Rising", "top_n": 2, "rebalance_sessions": 5}
    assert step_jobs(queue_connector) == [{"simulation_id": created["id"], "day": START.isoformat()}]

    run_jobs()

    simulation = db_session.get(Simulation, created["id"])
    assert simulation.status is SimulationStatus.REVEALED
    assert simulation.simulation_date == SESSIONS[-1]

    # Rebalanced every 5 sessions, each date's Radar stored.
    rebalance_dates = SESSIONS[:-1:5]
    stored = set(db_session.scalars(select(SimulationRadar.day).where(SimulationRadar.currency == "USD")))
    assert set(rebalance_dates) <= stored

    orders = list(simulation.orders)
    assert all(o.placed_on in rebalance_dates for o in orders)
    assert all(o.status is SimulationOrderStatus.FILLED for o in orders)
    assert "DDD" not in {o.symbol for o in orders}

    # START: the two steepest risers, 5,000 each, fractional units at NEXT's open, fee included.
    first = [o for o in orders if o.placed_on == START]
    nxt = SESSIONS[1]
    assert [(o.side, o.symbol, o.amount) for o in first] == [
        (SimulationOrderSide.BUY, "AAA", Decimal("5000")),
        (SimulationOrderSide.BUY, "BBB", Decimal("5000")),
    ]
    for order in first:
        assert order.filled_on == nxt
        tx = order.transaction
        assert (tx.units, tx.price) == (units_for(Decimal(5000), price(order.symbol, nxt)), Decimal(str(price(order.symbol, nxt))))
        assert tx.fees == (tx.units * tx.price * FEE).quantize(Decimal("1e-10"))

    # Later: AAA left the top 2 and CCC entered, on the same date, once.
    later = [o for o in orders if o.placed_on != START]
    assert [(o.side, o.symbol) for o in later] == [(SimulationOrderSide.SELL, "AAA"), (SimulationOrderSide.BUY, "CCC")]
    sell, buy = later
    swap = sell.placed_on
    assert buy.placed_on == swap and swap > SESSIONS[SWITCH]
    assert sell.units == first[0].transaction.units
    # The entrant gets the Cash plus the leaver's value at the swap date's close...
    cash_before = Decimal(10000) - sum(
        (o.transaction.units * o.transaction.price + o.transaction.fees for o in first), Decimal(0)
    )
    estimate = cash_before + sell.units * Decimal(str(price("AAA", swap)))
    assert buy.amount == estimate.quantize(Decimal("1e-10"), rounding=ROUND_DOWN)
    # ...and buys at the next open with what the Sell really raised (AAA fell).
    fill_day = SESSIONS[SESSIONS.index(swap) + 1]
    assert sell.filled_on == buy.filled_on == fill_day
    raised = sell.units * Decimal(str(price("AAA", fill_day))) * (1 - FEE)
    assert raised < sell.units * Decimal(str(price("AAA", swap)))
    assert buy.transaction.units == units_for(cash_before + raised, price("CCC", fill_day))
    assert buy.note == "Reduced to what the Cash left could buy"
    assert buy.rationale == "Entered the top 2 of Rising (ranked 2)"
    assert sell.rationale == "Left the top 2 of Rising"

    # The Reveal: the same scoring and baselines, the top N by Vigor the rule's N.
    body = client.get(f"/api/simulations/{created['id']}/reveal", headers=auth_headers).json()
    assert body["status"] == "ready"
    assert body["instruments_bought"] == 2
    top = {b["kind"]: b for b in body["baselines"]}["top_vigor"]
    assert top["members"] == ["DDD", "CCC"]
    assert body["start_date"] == START.isoformat() and body["end_date"] == SESSIONS[-1].isoformat()


def test_backtests_are_listed_and_recorded_under_their_rule(
    client: TestClient, auth_headers: dict, db_session: Session, run_jobs
) -> None:
    rule = create_rule(client, auth_headers)
    created = start_backtest(client, auth_headers, rule).json()
    run_jobs()

    listed = client.get("/api/simulations", headers=auth_headers).json()["simulations"]
    assert [(s["id"], s["player"]["name"], s["status"]) for s in listed] == [(created["id"], "Steepest two", "revealed")]
    assert listed[0]["reveal"] is not None

    record = client.get("/api/simulations/training-record", headers=auth_headers).json()["players"]
    you, ruled = record
    assert you["player"] == {
        "kind": "user",
        "api_key_id": None,
        "selection_rule_id": None,
        "name": None,
        "revoked": False,
        "deleted": False,
    }
    assert you["horizons"] == []
    assert ruled["player"] == {
        "kind": "selection_rule",
        "api_key_id": None,
        "selection_rule_id": rule["id"],
        "name": "Steepest two",
        "revoked": False,
        "deleted": False,
    }
    assert [s["simulation_id"] for h in ruled["horizons"] for s in h["simulations"]] == [created["id"]]

    # Deleted, the rule still names its Backtests, marked.
    client.delete(f"/api/selection-rules/{rule['id']}", headers=auth_headers)
    record = client.get("/api/simulations/training-record", headers=auth_headers).json()["players"]
    assert record[1]["player"]["deleted"] is True and record[1]["player"]["revoked"] is False
    assert record[1]["horizons"]
    assert client.get(f"/api/simulations/{created['id']}", headers=auth_headers).json()["player"]["name"] == "Steepest two"


def test_a_backtest_keeps_the_rule_it_ran_with(
    client: TestClient, auth_headers: dict, db_session: Session
) -> None:
    rule = create_rule(client, auth_headers)
    created = start_backtest(client, auth_headers, rule).json()

    db_session.get(RadarPreset, 1).config = {"sort": {"key": "symbol"}}
    client.put(
        f"/api/selection-rules/{rule['id']}",
        json={"name": "Steepest two", "preset_id": 3, "top_n": 4, "rebalance_sessions": 20},
        headers=auth_headers,
    )
    db_session.commit()

    kept = db_session.get(SimulationBacktest, created["id"])
    assert (kept.preset_name, kept.preset_config, kept.top_n, kept.rebalance_sessions) == ("Rising", RISING, 2, 5)


def test_nobody_makes_a_backtests_choices_by_hand(client: TestClient, auth_headers: dict) -> None:
    rule = create_rule(client, auth_headers)
    created = start_backtest(client, auth_headers, rule).json()
    url = f"/api/simulations/{created['id']}"

    buy = client.post(f"{url}/orders", json={"side": "buy", "instrument": "AAA", "amount": 100}, headers=auth_headers)
    advance = client.post(f"{url}/advance", json={"sessions": 5}, headers=auth_headers)
    to_horizon = client.post(f"{url}/advance", json={"to_horizon": True}, headers=auth_headers)

    assert buy.status_code == advance.status_code == to_horizon.status_code == 409
    assert "Selection Rule" in buy.json()["detail"]


def test_a_step_already_done_does_nothing(client: TestClient, auth_headers: dict, db_session: Session) -> None:
    rule = create_rule(client, auth_headers)
    created = start_backtest(client, auth_headers, rule).json()

    assert tasks.run_backtest_step(created["id"], START) is True
    assert tasks.run_backtest_step(created["id"], START) is False
    db_session.expire_all()
    simulation = db_session.get(Simulation, created["id"])
    assert simulation.simulation_date == SESSIONS[5] and len(simulation.orders) == 2


def test_a_backtest_that_cant_run_fails_for_good(
    client: TestClient, auth_headers: dict, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    rule = create_rule(client, auth_headers)
    created = start_backtest(client, auth_headers, rule).json()

    def unavailable(*args, **kwargs):
        raise RuntimeError("market data unavailable")

    monkeypatch.setattr(backtest.radar_store, "compute_and_store", unavailable)
    with pytest.raises(RuntimeError):
        tasks.run_backtest_step(created["id"], START)
    assert tasks.run_backtest_step(created["id"], START, last_attempt=True) is False

    db_session.expire_all()
    assert db_session.get(Simulation, created["id"]).status is SimulationStatus.REVEAL_FAILED
    body = client.get(f"/api/simulations/{created['id']}/reveal", headers=auth_headers).json()
    assert body["status"] == "failed" and "The Backtest couldn't run" in body["failure"]
    assert DEFAULT_RETRY.max_attempts


def test_the_daily_run_requeues_running_backtests_and_never_rides_them(
    client: TestClient, auth_headers: dict, db_session: Session, queue_connector: InMemoryConnector
) -> None:
    rule = create_rule(client, auth_headers)
    created = start_backtest(client, auth_headers, rule).json()
    queue_connector.jobs.clear()

    assert tasks.run_stale_simulations(today=date(2030, 1, 1)) == 0

    assert step_jobs(queue_connector) == [{"simulation_id": created["id"], "day": START.isoformat()}]
    db_session.expire_all()
    assert db_session.get(Simulation, created["id"]).status is SimulationStatus.ACTIVE


def test_a_rule_is_the_users_own(client: TestClient, auth_headers: dict, db_session: Session) -> None:
    other = User(id=2, email="other@example.com", hashed_password="x", is_active=True)
    db_session.add(other)
    db_session.add(SelectionRule(id=50, user_id=2, name="Theirs", preset_id=1, top_n=2, rebalance_sessions=5))
    db_session.commit()

    assert start_backtest(client, auth_headers, {"id": 50}).status_code == 404
    assert client.delete("/api/selection-rules/50", headers=auth_headers).status_code == 404


def test_a_radar_still_missing_after_computing_fails_the_step(
    client: TestClient, auth_headers: dict, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Never left active doing nothing: the step raises (the job retries),
    and its last attempt fails the Backtest."""
    rule = create_rule(client, auth_headers)
    created = start_backtest(client, auth_headers, rule).json()
    monkeypatch.setattr(backtest.radar_store, "compute_and_store", lambda db, day, currency: False)

    with pytest.raises(backtest.RadarMissingError):
        tasks.run_backtest_step(created["id"], START)
    assert tasks.run_backtest_step(created["id"], START, last_attempt=True) is False

    db_session.expire_all()
    assert db_session.get(Simulation, created["id"]).status is SimulationStatus.REVEAL_FAILED


def test_a_shared_radar_card_no_longer_a_candidate_is_skipped(
    client: TestClient, auth_headers: dict, db_session: Session, caplog: pytest.LogCaptureFixture
) -> None:
    """AAA is on START's stored Radar, then loses its currency (no longer a
    candidate): the rule holds the next ones instead."""
    rule = create_rule(client, auth_headers)
    created = start_backtest(client, auth_headers, rule).json()
    from asistrader.simulation import radar_store

    radar_store.compute_and_store(db_session, START, "USD")
    db_session.get(Ticker, "AAA").currency = None
    db_session.commit()

    assert tasks.run_backtest_step(created["id"], START) is True

    db_session.expire_all()
    bought = [o.symbol for o in db_session.get(Simulation, created["id"]).orders]
    assert bought == ["BBB"]
    assert "AAA isn't a candidate any more" in caplog.text


def test_a_rule_can_rank_by_clean_momentum(
    client: TestClient, auth_headers: dict, db_session: Session, sample_user: User, market: FakeBars, run_jobs
) -> None:
    # On START, AAA is first by symbol, JUMP by Momentum Score (flat, then
    # 2.5 times higher in one day) and STEADY by Clean Momentum.
    def add(symbol: str, close: Callable[[int], float]) -> None:
        bars = [Bar(d, c, c, c, c, c, 1.0) for i, d in enumerate(DAYS) for c in [close(i - K0)]]
        market.add_bars(symbol, bars)
        db_session.add(Ticker(symbol=symbol, name=f"{symbol} Inc", currency="USD"))

    add("JUMP", lambda k: 250.0 if k > -15 else 100.0)
    add("STEADY", lambda k: 100 * math.exp(0.0065 * k))
    config = {"ticker": {"trendSign": "allUp"}, "sort": {"key": "cleanMomentum", "dir": "desc"}}
    db_session.add(RadarPreset(id=9, user_id=sample_user.id, name="Clean", config=config))
    db_session.commit()
    rule = create_rule(client, auth_headers, name="Cleanest one", preset_id=9, top_n=1, rebalance_sessions=20)
    created = start_backtest(client, auth_headers, rule).json()
    run_jobs()

    cards = {s: e.card for s, e in radar_store.stored(db_session, START, "USD").instruments.items()}
    assert min(cards) == "AAA"
    assert max(cards, key=lambda s: cards[s].momentum.score) == "JUMP"
    simulation = db_session.get(Simulation, created["id"])
    assert simulation.status is SimulationStatus.REVEALED
    assert [o.symbol for o in simulation.orders if o.placed_on == START] == ["STEADY"]
