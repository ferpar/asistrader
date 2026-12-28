"""Starting a Simulation and serving its past-date Radar (#153, ADR 0011).

A Player (the user, or one of their `simulation` API keys) starts a
Simulation; the `simulation` worker computes the start date's Radar; reading
it is `pending` until then. Nothing after the Simulation Date leaves the
server, and a Blind Simulation shows no symbol, name, currency, Market,
Exchange, calendar date or price level.
"""

import asyncio
import importlib.util
import json
import re
from collections.abc import Generator, Iterator
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi.testclient import TestClient
from procrastinate.testing import InMemoryConnector
from sqlalchemy.orm import Session

from asistrader import tasks
from asistrader.market_data import wiring
from asistrader.market_data.bars import Bar
from asistrader.market_data.bars.fake import FakeBars
from asistrader.market_data.fx.fake import FakeFx
from asistrader.market_data.splits.fake import FakeSplits
from asistrader.models.db import (
    Benchmark,
    Portfolio,
    Simulation,
    SimulationMode,
    SimulationRadar,
    Ticker,
    User,
)
from asistrader.queue import app as queue_app
from asistrader.simulation.service import add_months

TODAY = date.today()
DAY = date(2019, 6, 3)  # a Monday
SPLIT_DAY = date(2021, 6, 1)


def weekdays(start: date, end: date) -> list[date]:
    out, day = [], start
    while day <= end:
        if day.weekday() < 5:
            out.append(day)
        day += timedelta(days=1)
    return out


DAYS = weekdays(date(2015, 1, 1), TODAY)

#: Days EURO's Market is closed and ACME's isn't: a Blind card mustn't show them.
EURO_HOLIDAYS = {date(2018, 12, 26), date(2019, 4, 22), date(2019, 5, 1)}

#: Closes after DAY are far above anything before it, so one leaking shows.
LATER = 1_000_000.0


def price(symbol: str, i: int, d: date) -> float:
    if d > DAY:
        return LATER + i
    start, growth = {
        "ACME": (40.0, 0.0004),
        "EURO": (25.0, 0.0002),
        "LATE": (8.0, 0.0003),
        "NOCCY": (5.0, 0.0001),
        "^GSPC": (2000.0, 0.0003),
        "^STOXX": (300.0, 0.0001),
    }[symbol]
    return start * (1 + growth * i) + (start * 0.02 if i % 6 < 3 else -start * 0.02)


def eur_usd(i: int, d: date) -> float:
    return 1.2 if d <= DAY else 50.0


@pytest.fixture
def market() -> Iterator[tuple[FakeBars, FakeFx, FakeSplits]]:
    bars, fx, splits = FakeBars(), FakeFx(), FakeSplits()
    for symbol in ("ACME", "EURO", "NOCCY", "^GSPC", "^STOXX"):
        bars.add_bars(
            symbol,
            [
                Bar(d, None, None, None, price(symbol, i, d), price(symbol, i, d), 1.0)
                for i, d in enumerate(DAYS)
                if not (symbol == "EURO" and d in EURO_HOLIDAYS)
            ],
        )
    late = [d for d in DAYS if d >= date(2019, 1, 1)]
    bars.add_bars("LATE", [Bar(d, None, None, None, price("LATE", i, d), None, 1.0) for i, d in enumerate(late)])
    for i, d in enumerate(DAYS):
        fx.set_rate("EUR", d, eur_usd(i, d))
    # Stored closes are in the latest basis: before the split, half what traded.
    splits.add_split("ACME", SPLIT_DAY, 2)
    previous = wiring.install(
        replace(
            wiring.current(),
            bars=wiring.shared(bars),
            fx=wiring.shared(fx),
            splits=wiring.shared(splits),
        )
    )
    yield bars, fx, splits
    wiring.install(previous)


@pytest.fixture
def universe(db_session: Session, market) -> None:
    db_session.add_all(
        [
            Ticker(symbol="ACME", name="Acme Corp", currency="USD", listing_country="US", tradingview_code="NASDAQ:ACME"),
            Ticker(symbol="EURO", name="Euro Widgets SE", currency="EUR", listing_country="DE", tradingview_code="XETR:EURO"),
            Ticker(symbol="LATE", name="Late Listing Inc", currency="USD", listing_country="US", tradingview_code="NYSE:LATE"),
            Ticker(symbol="NOCCY", name="No Currency Ltd", currency=None),
            Benchmark(symbol="^GSPC", name="S&P 500", currency="USD", listing_country="US"),
            Benchmark(symbol="^STOXX", name="STOXX Europe 600", currency="EUR", listing_country="DE"),
        ]
    )
    db_session.commit()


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
    body = {"mode": "named", "horizon_months": 3, **settings}
    response = client.post("/api/simulations", json=body, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def radar(client: TestClient, headers: dict[str, str], simulation_id: int) -> dict:
    response = client.get(f"/api/simulations/{simulation_id}/radar", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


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


def numbers(value) -> Iterator[float]:
    if isinstance(value, bool):
        return
    if isinstance(value, (int, float)):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from numbers(v)
    elif isinstance(value, list):
        for v in value:
            yield from numbers(v)


ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")

pytestmark = pytest.mark.usefixtures("universe")


# --- Starting ----------------------------------------------------------------


def test_starting_fills_in_the_defaults_and_queues_the_radar(
    client: TestClient, auth_headers: dict[str, str], queue_connector: InMemoryConnector, db_session: Session
) -> None:
    created = start(client, auth_headers, mode="blind")

    assert created["mode"] == "blind"
    assert created["horizon_months"] == 3
    assert created["benchmark"] == "Benchmark A"
    assert created["currency"] == "EUR"
    assert created["capital"] == 10_000
    assert created["fee"] == 0.001
    assert created["sessions_elapsed"] == 0
    assert created["start_date"] is None and created["simulation_date"] is None
    assert created["radar"] == "pending"
    assert created["player"] == {"kind": "user", "api_key_id": None, "name": None, "selection_rule_id": None}

    stored = db_session.get(Simulation, created["id"])
    assert stored.benchmark == "^GSPC"
    assert date(2016, 1, 1) <= stored.start_date <= add_months(TODAY, -3)
    assert stored.start_date in DAYS
    assert stored.simulation_date == stored.start_date

    jobs = [j for j in queue_connector.jobs.values() if j["status"] == "todo"]
    assert [(j["task_name"], j["queue_name"], j["args"]) for j in jobs] == [
        (
            "asistrader.tasks.compute_simulation_radar",
            "simulation",
            {"day": stored.start_date.isoformat(), "currency": "EUR"},
        )
    ]


def test_the_currency_defaults_to_the_users_portfolio_currency(
    client: TestClient, auth_headers: dict[str, str], db_session: Session, sample_user: User
) -> None:
    db_session.add(Portfolio(user_id=sample_user.id, name="Long term", currency="USD"))
    db_session.commit()

    assert start(client, auth_headers)["currency"] == "USD"


def test_an_unsupported_portfolio_currency_defaults_to_eur(
    client: TestClient, auth_headers: dict[str, str], db_session: Session, sample_user: User
) -> None:
    # Pence: a sub-unit, not a currency a Simulation can be in.
    db_session.add(Portfolio(user_id=sample_user.id, name="London", currency="GBp"))
    db_session.commit()

    assert start(client, auth_headers)["currency"] == "EUR"


def test_a_named_simulation_may_choose_its_start_date(client: TestClient, auth_headers: dict[str, str]) -> None:
    created = start(client, auth_headers, start_date="2019-06-01", benchmark="^stoxx", currency="USD", capital=5000, fee=0)

    # A Saturday: its last session before.
    assert created["start_date"] == "2019-05-31"
    assert created["simulation_date"] == "2019-05-31"
    assert created["horizon_date"] == "2019-08-31"
    assert created["benchmark"] == "^STOXX"
    assert (created["currency"], created["capital"], created["fee"]) == ("USD", 5000, 0)


@pytest.mark.parametrize(
    "settings",
    [
        {"mode": "blind", "start_date": "2019-06-03"},
        {"start_date": "2015-06-01"},
        {"start_date": add_months(TODAY, -2).isoformat()},
        {"benchmark": "^NOPE"},
        {"currency": "JPY"},
        {"horizon_months": 4},
        {"fee": -0.01},
        {"capital": 0},
    ],
)
def test_settings_it_cannot_start_with_are_refused(
    client: TestClient, auth_headers: dict[str, str], settings: dict
) -> None:
    body = {"mode": "named", "horizon_months": 3, **settings}
    response = client.post("/api/simulations", json=body, headers=auth_headers)
    assert response.status_code == 422, response.text


def test_a_start_date_needs_enough_of_the_universe(client: TestClient, auth_headers: dict[str, str]) -> None:
    # On 2016-01-04 ACME and EURO have a year of history, LATE none: 2 of 3 is enough.
    assert start(client, auth_headers, start_date="2016-01-04")["start_date"] == "2016-01-04"


def test_too_little_of_the_universe_is_refused(
    client: TestClient, auth_headers: dict[str, str], market
) -> None:
    bars, _, _ = market
    # Only ACME left of 3: never enough.
    bars._bars.pop("EURO")
    bars._bars.pop("LATE")

    response = client.post("/api/simulations", json={"mode": "blind", "horizon_months": 3}, headers=auth_headers)

    assert response.status_code == 422


# --- The Radar ---------------------------------------------------------------


def test_the_radar_is_pending_until_the_worker_stores_it(
    client: TestClient, auth_headers: dict[str, str], run_jobs, queue_connector: InMemoryConnector
) -> None:
    created = start(client, auth_headers, start_date=DAY.isoformat())
    pending = radar(client, auth_headers, created["id"])
    assert pending["status"] == "pending"
    assert pending["instruments"] == [] and pending["benchmark"] is None

    run_jobs()

    ready = radar(client, auth_headers, created["id"])
    assert ready["status"] == "ready"
    assert [c["id"] for c in ready["instruments"]] == ["ACME", "EURO"]  # LATE isn't eligible, NOCCY has no currency
    assert ready["benchmark"]["id"] == "^GSPC"
    assert client.get(f"/api/simulations/{created['id']}", headers=auth_headers).json()["radar"] == "ready"


def test_a_radar_is_shared_by_every_simulation_on_its_day_and_currency(
    client: TestClient, auth_headers: dict[str, str], run_jobs, db_session: Session
) -> None:
    first = start(client, auth_headers, start_date=DAY.isoformat())
    run_jobs()
    second = start(client, auth_headers, start_date=DAY.isoformat(), benchmark="^STOXX")

    assert second["radar"] == "ready"
    assert db_session.query(SimulationRadar).count() == 1
    assert radar(client, auth_headers, second["id"])["benchmark"]["id"] == "^STOXX"
    assert radar(client, auth_headers, first["id"])["instruments"] == radar(client, auth_headers, second["id"])["instruments"]


def test_reading_a_pending_radar_queues_it_again(
    client: TestClient, auth_headers: dict[str, str], queue_connector: InMemoryConnector
) -> None:
    created = start(client, auth_headers, start_date=DAY.isoformat())
    queue_connector.jobs.clear()

    radar(client, auth_headers, created["id"])

    assert [j["task_name"] for j in queue_connector.jobs.values()] == ["asistrader.tasks.compute_simulation_radar"]


def test_a_named_radar_is_in_the_simulation_s_currency_as_traded_that_day(
    client: TestClient, auth_headers: dict[str, str], run_jobs
) -> None:
    created = start(client, auth_headers, start_date=DAY.isoformat(), currency="EUR")
    run_jobs()

    cards = {c["id"]: c for c in radar(client, auth_headers, created["id"])["instruments"]}
    i = DAYS.index(DAY)
    acme = cards["ACME"]
    # USD to EUR at the day's rate, and the 2-for-1 after the day undone.
    assert acme["last_close"]["close"] == pytest.approx(price("ACME", i, DAY) * 2 / 1.2)
    assert acme["last_close"]["date"] == DAY.isoformat()
    assert cards["EURO"]["last_close"]["close"] == pytest.approx(price("EURO", i, DAY))
    assert (acme["symbol"], acme["name"], acme["market"], acme["exchange"]) == ("ACME", "Acme Corp", "US", "NASDAQ")


def test_nothing_after_the_simulation_date_reaches_a_named_simulation(
    client: TestClient, auth_headers: dict[str, str], run_jobs, market, db_session: Session
) -> None:
    created = start(client, auth_headers, start_date=DAY.isoformat(), currency="EUR")
    run_jobs()
    responses = [
        radar(client, auth_headers, created["id"]),
        client.get(f"/api/simulations/{created['id']}", headers=auth_headers).json(),
        client.get("/api/simulations", headers=auth_headers).json(),
    ]
    text = json.dumps(responses)

    horizon = created["horizon_date"]
    assert {d for d in ISO_DATE.findall(text) if d > DAY.isoformat()} == {horizon}
    # Later closes and rates are huge: none reached a figure.
    assert max(abs(n) for n in numbers(responses[0])) < 10_000

    # And changing everything after the day changes nothing served.
    bars, fx, _ = market
    for symbol in ("ACME", "EURO", "^GSPC"):
        bars.add_bars(symbol, [Bar(d, None, None, None, 3.0, 3.0, 1.0) for d in DAYS if d > DAY])
    for d in DAYS:
        if d > DAY:
            fx.set_rate("EUR", d, 0.01)
    db_session.query(SimulationRadar).delete()
    db_session.commit()
    tasks.queue_simulation_radar(DAY, "EUR")
    run_jobs()
    assert radar(client, auth_headers, created["id"]) == responses[0]


def test_a_blind_radar_shows_no_names_dates_or_price_levels(
    client: TestClient, auth_headers: dict[str, str], run_jobs, db_session: Session
) -> None:
    created = start(client, auth_headers, mode="blind", currency="EUR")
    simulation = db_session.get(Simulation, created["id"])
    simulation.start_date = simulation.simulation_date = DAY  # a known day, to check figures
    db_session.commit()
    tasks.queue_simulation_radar(DAY, "EUR")
    run_jobs()

    shown = radar(client, auth_headers, created["id"])
    view = client.get(f"/api/simulations/{created['id']}", headers=auth_headers).json()
    listed = client.get("/api/simulations", headers=auth_headers).json()
    text = json.dumps([shown, view, listed])

    assert ISO_DATE.search(text) is None
    hidden = {"ACME", "EURO", "^GSPC", "Acme Corp", "Euro Widgets SE", "S&P 500", "USD", "US", "DE", "NASDAQ", "XETR"}
    assert hidden.isdisjoint(strings(shown))
    assert hidden.isdisjoint(strings(view))
    assert {"USD", "US", "DE", "NASDAQ", "XETR", "^GSPC", "S&P 500"}.isdisjoint(strings(view))

    assert sorted(c["id"] for c in shown["instruments"]) == ["Instrument 1", "Instrument 2"]
    assert shown["date"] is None and shown["sessions_elapsed"] == 0
    for card in [*shown["instruments"], shown["benchmark"]]:
        assert (card["symbol"], card["name"], card["market"], card["exchange"]) == (None, None, None, None)
        assert card["last_close"]["date"] is None and card["last_close"]["session_offset"] == 0
        pivots = card["rsi"]["pivots"]["highs"] + card["rsi"]["pivots"]["lows"]
        assert pivots and all(p["date"] is None and p["session_offset"] < 0 for p in pivots)
        assert all(p["session_offset"] == p["index"] - 252 for p in pivots)
        # Every card's series on the same 253 sessions: no holiday or listing age shows.
        assert len(card["rsi"]["series"]) == 253
        assert None not in card["rsi"]["series"]
    assert shown["benchmark"]["id"] == "Benchmark A"

    # Rebased: the window's first close is 100.
    window = [d for d in DAYS if DAY - timedelta(days=400) <= d <= DAY]
    first, i = DAYS.index(window[0]), DAYS.index(DAY)
    rebased = {round(c["last_close"]["close"], 6) for c in shown["instruments"]}
    expected = {
        round(100 * price(s, i, DAY) / price(s, first, window[0]), 6) for s in ("ACME", "EURO")
    }
    assert rebased == expected
    gspc = shown["benchmark"]["last_close"]["close"]
    assert gspc == pytest.approx(100 * price("^GSPC", i, DAY) / price("^GSPC", first, window[0]))
    # No absolute level of any instrument shows.
    raw = {round(price(s, i, DAY) * f, 4) for s in ("ACME", "EURO", "^GSPC") for f in (1, 2, 1 / 1.2, 2 / 1.2, 1.2)}
    assert raw.isdisjoint(round(n, 4) for n in numbers(shown))


def test_blind_aliases_are_stable_and_do_not_follow_the_symbols(
    client: TestClient, auth_headers: dict[str, str], run_jobs, db_session: Session, sample_user: User
) -> None:
    simulations = [
        Simulation(
            user_id=sample_user.id,
            mode=SimulationMode.BLIND,
            horizon_months=3,
            benchmark="^GSPC",
            currency="EUR",
            capital=10_000,
            fee=0.001,
            start_date=DAY,
            simulation_date=DAY,
        )
        for _ in range(20)
    ]
    db_session.add_all(simulations)
    db_session.commit()
    tasks.queue_simulation_radar(DAY, "EUR")
    run_jobs()

    i, first_i = DAYS.index(DAY), DAYS.index([d for d in DAYS if d >= DAY - timedelta(days=400)][0])
    acme = 100 * price("ACME", i, DAY) / price("ACME", first_i, DAYS[first_i])
    acme_aliases = set()
    for simulation in simulations:
        shown = radar(client, auth_headers, simulation.id)
        assert radar(client, auth_headers, simulation.id) == shown
        acme_aliases.add(
            next(c["id"] for c in shown["instruments"] if c["last_close"]["close"] == pytest.approx(acme))
        )
    # Shuffled per Simulation: ACME isn't always the first alias.
    assert acme_aliases == {"Instrument 1", "Instrument 2"}


# --- Players -----------------------------------------------------------------


@pytest.fixture
def key(client: TestClient, auth_headers: dict[str, str]) -> Generator[dict, None, None]:
    created = client.post("/api/api-keys", json={"name": "Claude"}, headers=auth_headers).json()
    yield {"id": created["api_key"]["id"], "headers": {"Authorization": f"Bearer {created['key']}"}}


def test_an_agent_always_plays_blind(client: TestClient, key: dict) -> None:
    response = client.post(
        "/api/simulations", json={"mode": "named", "horizon_months": 3}, headers=key["headers"]
    )

    assert response.status_code == 422
    assert "Blind" in response.json()["detail"]
    assert client.get("/api/simulations", headers=key["headers"]).json()["simulations"] == []


def test_a_key_plays_as_its_own_player(client: TestClient, auth_headers: dict[str, str], key: dict) -> None:
    mine = start(client, auth_headers)
    theirs = start(client, key["headers"], mode="blind")

    assert theirs["player"] == {"kind": "agent", "api_key_id": key["id"], "name": "Claude", "selection_rule_id": None}
    # A user sees their own Simulations and their keys'; a key only its own.
    assert [s["id"] for s in client.get("/api/simulations", headers=auth_headers).json()["simulations"]] == [
        theirs["id"],
        mine["id"],
    ]
    assert [s["id"] for s in client.get("/api/simulations", headers=key["headers"]).json()["simulations"]] == [
        theirs["id"]
    ]
    assert client.get(f"/api/simulations/{mine['id']}", headers=key["headers"]).status_code == 404
    assert client.get(f"/api/simulations/{mine['id']}/radar", headers=key["headers"]).status_code == 404
    assert client.get(f"/api/simulations/{theirs['id']}/radar", headers=key["headers"]).status_code == 200
    assert client.get(f"/api/simulations/{theirs['id']}", headers=auth_headers).status_code == 200


def test_another_users_simulations_are_not_found(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    db_session.add(User(id=2, email="other@example.com", hashed_password="x", is_active=True))
    db_session.commit()
    mine = start(client, auth_headers)
    db_session.get(Simulation, mine["id"]).user_id = 2
    db_session.commit()

    assert client.get(f"/api/simulations/{mine['id']}", headers=auth_headers).status_code == 404
    assert client.get("/api/simulations", headers=auth_headers).json()["simulations"] == []


def test_simulations_need_a_login(client: TestClient) -> None:
    assert client.get("/api/simulations").status_code in (401, 403)


def test_nothing_after_the_simulation_date_reaches_a_blind_simulation(
    client: TestClient, auth_headers: dict[str, str], run_jobs, market, db_session: Session
) -> None:
    created = start(client, auth_headers, mode="blind", currency="EUR")
    simulation = db_session.get(Simulation, created["id"])
    simulation.start_date = simulation.simulation_date = DAY
    db_session.commit()
    tasks.queue_simulation_radar(DAY, "EUR")
    run_jobs()
    shown = radar(client, auth_headers, created["id"])
    assert shown["status"] == "ready"
    # Later closes and rates are huge: none reached a figure.
    assert max(abs(n) for n in numbers(shown)) < 10_000

    # And changing everything after the day changes nothing served.
    bars, fx, _ = market
    for symbol in ("ACME", "EURO", "^GSPC"):
        bars.add_bars(symbol, [Bar(d, None, None, None, 3.0, 3.0, 1.0) for d in DAYS if d > DAY])
    for d in DAYS:
        if d > DAY:
            fx.set_rate("EUR", d, 0.01)
    db_session.query(SimulationRadar).delete()
    db_session.commit()
    tasks.queue_simulation_radar(DAY, "EUR")
    run_jobs()
    assert radar(client, auth_headers, created["id"]) == shown


def test_the_simulation_date_counts_benchmark_sessions_not_calendar_days(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    created = start(client, auth_headers, mode="blind")
    simulation = db_session.get(Simulation, created["id"])
    simulation.start_date = DAY  # a Monday
    simulation.simulation_date = DAY + timedelta(days=14)  # two weeks later
    db_session.commit()

    view = client.get(f"/api/simulations/{created['id']}", headers=auth_headers).json()

    assert view["sessions_elapsed"] == 10
    assert radar(client, auth_headers, created["id"])["sessions_elapsed"] == 10
    listed = client.get("/api/simulations", headers=auth_headers).json()["simulations"]
    assert listed[0]["sessions_elapsed"] == 10


MIGRATION_049 = Path(__file__).resolve().parents[2] / "alembic/versions/049_simulation_radar_clean_momentum.py"


def test_a_radar_stored_before_clean_momentum_is_computed_again_after_the_migration(
    client: TestClient, auth_headers: dict[str, str], run_jobs, db_session: Session
) -> None:
    created = start(client, auth_headers, start_date=DAY.isoformat(), currency="EUR")
    run_jobs()
    before = radar(client, auth_headers, created["id"])
    # As stored before #175: cards without Clean Momentum.
    row = db_session.query(SimulationRadar).one()
    for cards in ("instruments", "benchmarks"):
        old = json.loads(json.dumps(getattr(row, cards)))
        for entry in old.values():
            del entry["card"]["clean_momentum"]
        setattr(row, cards, old)
    db_session.commit()

    spec = importlib.util.spec_from_file_location("migration_049", MIGRATION_049)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    with Operations.context(MigrationContext.configure(connection=db_session.connection())):
        migration.upgrade()
    db_session.commit()
    db_session.expire_all()

    # Pending, never an error; and reading it queued it.
    assert radar(client, auth_headers, created["id"])["status"] == "pending"
    run_jobs()
    after = radar(client, auth_headers, created["id"])
    assert after == before
    assert all("score" in card["clean_momentum"] for card in after["instruments"])
    assert after["benchmark"]["clean_momentum"] is None
