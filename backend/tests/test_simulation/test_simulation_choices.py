"""Buying, selling and advancing the clock of a Simulation (#154, ADR 0011).

A Player's Buy (an amount) or Sell (units) placed on the Simulation Date is
pending until the clock moves past it, then fills at the next session's open
with the Simulation's fee, as a Transaction of its Simulated Portfolio. That
Portfolio has no Implicit Funding, can't short and takes no other Deposits,
and is kept apart from the user's Portfolios. Nothing after the Simulation
Date leaves the server: not by placing or cancelling an order, not by
reading the Portfolio.
"""

import asyncio
import json
import re
from collections.abc import Iterator
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import pytest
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
    PortfolioTransaction,
    Simulation,
    SimulationOrder,
    SimulationStatus,
    Ticker,
    User,
)
from asistrader.queue import app as queue_app
from asistrader.services.portfolio_computation_service import CashShortfallError, replay
from asistrader.services.vigor import history

ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
TODAY = date.today()
DAY = date(2019, 6, 3)  # a Monday: the start date
NEXT = date(2019, 6, 4)  # the session after it
SPLIT_DAY = date(2021, 6, 1)


def weekdays(start: date, end: date) -> list[date]:
    out, day = [], start
    while day <= end:
        if day.weekday() < 5:
            out.append(day)
        day += timedelta(days=1)
    return out


DAYS = weekdays(date(2015, 1, 1), TODAY)
#: The start date's Horizon (3 months) and the sessions up to it.
AHEAD = [d for d in DAYS if DAY < d <= date(2019, 9, 3)]

#: Stored (latest Split basis) open, close on NEXT and close later, after
#: DAY. ACME split 2-for-1 in 2021, so it traded at twice these: opened at 60
#: USD, closed at 66 on NEXT, 72 later.
AFTER = {"ACME": (30.0, 33.0, 36.0), "EURO": (30.0, 31.0, 31.0), "^GSPC": (2900.0, 2950.0, 2950.0)}
#: USD per EUR: 1.2 up to DAY, 1.25 after (so 1 USD = 0.8 EUR).
EUR_BEFORE, EUR_AFTER = 1.2, 1.25


def before(symbol: str, i: int) -> float:
    start, growth = {"ACME": (20.0, 0.0004), "EURO": (25.0, 0.0002), "LATE": (8.0, 0.0003), "^GSPC": (2000.0, 0.0003)}[
        symbol
    ]
    return start * (1 + growth * i) + (start * 0.02 if i % 6 < 3 else -start * 0.02)


def bar(symbol: str, i: int, d: date) -> Bar:
    if d <= DAY:
        p = before(symbol, i)
        return Bar(d, p, p, p, p, p, 1.0)
    o, first, later = AFTER[symbol]
    c = first if d == NEXT else later
    return Bar(d, o, max(o, c), min(o, c), c, c, 1.0)


@pytest.fixture
def market() -> Iterator[tuple[FakeBars, FakeFx, FakeSplits]]:
    bars, fx, splits = FakeBars(), FakeFx(), FakeSplits()
    for symbol in ("ACME", "EURO", "^GSPC"):
        bars.add_bars(symbol, [bar(symbol, i, d) for i, d in enumerate(DAYS)])
    late = [d for d in DAYS if d >= date(2019, 1, 1)]
    bars.add_bars("LATE", [Bar(d, 8.0, 8.0, 8.0, 8.0, 8.0, 1.0) for d in late])
    for d in DAYS:
        fx.set_rate("EUR", d, EUR_BEFORE if d <= DAY else EUR_AFTER)
    splits.add_split("ACME", SPLIT_DAY, 2)
    previous = wiring.install(
        replace(wiring.current(), bars=wiring.shared(bars), fx=wiring.shared(fx), splits=wiring.shared(splits))
    )
    yield bars, fx, splits
    wiring.install(previous)


@pytest.fixture(autouse=True)
def universe(db_session: Session, market) -> None:
    db_session.add_all(
        [
            Ticker(symbol="ACME", name="Acme Corp", currency="USD", listing_country="US", tradingview_code="NASDAQ:ACME"),
            Ticker(symbol="EURO", name="Euro Widgets SE", currency="EUR", listing_country="DE", tradingview_code="XETR:EURO"),
            Ticker(symbol="LATE", name="Late Listing Inc", currency="USD", listing_country="US"),
            Benchmark(symbol="^GSPC", name="S&P 500", currency="USD", listing_country="US"),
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
    body = {"mode": "named", "horizon_months": 3, "start_date": DAY.isoformat(), "currency": "EUR", **settings}
    response = client.post("/api/simulations", json=body, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def start_blind(client: TestClient, headers: dict[str, str], db: Session) -> dict:
    """A Blind Simulation moved to DAY (a known day, to check figures)."""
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


def order(client: TestClient, headers: dict[str, str], simulation: dict, **body):
    return client.post(url(simulation, "/orders"), json=body, headers=headers)


def placed(client: TestClient, headers: dict[str, str], simulation: dict, **body) -> dict:
    response = order(client, headers, simulation, **body)
    assert response.status_code == 201, response.text
    return response.json()


def advance(client: TestClient, headers: dict[str, str], simulation: dict, sessions: int):
    return client.post(url(simulation, "/advance"), json={"sessions": sessions}, headers=headers)


def get(client: TestClient, headers: dict[str, str], simulation: dict, path: str) -> dict:
    response = client.get(url(simulation, path), headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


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


# --- The Simulated Portfolio -------------------------------------------------


def test_starting_creates_its_simulated_portfolio_with_the_capital(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    created = start(client, auth_headers, capital=5000)

    simulation = db_session.get(Simulation, created["id"])
    portfolio = simulation.portfolio
    assert portfolio.simulated and portfolio.currency == "EUR"
    assert [(t.kind, t.date, t.amount) for t in portfolio.transactions] == [("deposit", DAY, Decimal(5000))]

    view = get(client, auth_headers, created, "/portfolio")
    assert (view["cash"], view["available_cash"], view["total_value"]) == (5000, 5000, 5000)
    assert view["holdings"] == [] and view["pending_orders"] == []
    assert view["performance_index"] == 100 and view["sessions_elapsed"] == 0 and view["date"] == DAY.isoformat()
    assert get(client, auth_headers, created, "/transactions")["transactions"] == [
        {
            "id": portfolio.transactions[0].id,
            "kind": "deposit",
            "session": 0,
            "date": DAY.isoformat(),
            "instrument": None,
            "units": None,
            "price": None,
            "fees": None,
            "amount": 5000,
            "rationale": None,
            "order_id": None,
        }
    ]


def test_simulated_portfolios_are_kept_apart_from_the_users(
    client: TestClient, auth_headers: dict[str, str], db_session: Session, sample_user: User
) -> None:
    created = start(client, auth_headers, currency="USD")
    portfolio_id = db_session.get(Simulation, created["id"]).portfolio_id

    assert client.get("/api/portfolios", headers=auth_headers).json()["portfolios"] == []
    for path in ("", "/summary", "/history", "/transactions"):
        assert client.get(f"/api/portfolios/{portfolio_id}{path}", headers=auth_headers).status_code == 404
    deposit = {"kind": "deposit", "date": DAY.isoformat(), "amount": "100"}
    assert (
        client.post(f"/api/portfolios/{portfolio_id}/transactions", json=deposit, headers=auth_headers).status_code
        == 404
    )
    # Its name is no user Portfolio's.
    mine = client.post("/api/portfolios", json={"name": f"Simulation {created['id']}"}, headers=auth_headers)
    assert mine.status_code == 201, mine.text
    # Nor is its currency the user's Portfolio currency.
    db_session.delete(db_session.get(Portfolio, mine.json()["portfolio"]["id"]))
    db_session.commit()
    assert start(client, auth_headers, currency=None)["currency"] == "EUR"
    # Nor in the Vigor history.
    assert history.portfolio(portfolio_id) not in history._universe(db_session)
    report = history.refresh(db_session, series=[history.portfolio(portfolio_id)])
    assert report.skipped == {history.portfolio(portfolio_id): "not found"}


def test_a_simulated_portfolio_has_no_implicit_funding(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    created = start(client, auth_headers, capital=100)
    portfolio = db_session.get(Simulation, created["id"]).portfolio
    db_session.add(
        PortfolioTransaction(
            portfolio_id=portfolio.id, kind="buy", date=NEXT, ticker="EURO", units=10, price=30, fees=0, fx_rate=1
        )
    )
    db_session.flush()

    with pytest.raises(CashShortfallError):
        replay(db_session, portfolio)


# --- Buying and selling ------------------------------------------------------


def test_a_buy_fills_at_the_next_sessions_open_with_the_fee(
    client: TestClient, auth_headers: dict[str, str], run_jobs, db_session: Session
) -> None:
    created = start(client, auth_headers)
    run_jobs()

    buy = placed(client, auth_headers, created, side="buy", instrument="ACME", amount=1000, rationale="Trend up")
    assert (buy["status"], buy["fill"], buy["placed_session"], buy["amount"]) == ("pending", None, 0, 1000)
    assert db_session.query(PortfolioTransaction).filter_by(kind="buy").count() == 0

    assert advance(client, auth_headers, created, 5).status_code == 200

    filled = get(client, auth_headers, created, "/orders")["orders"][0]
    assert filled["status"] == "filled" and filled["note"] is None
    # 60 USD as traded (the 2021 split undone) at 0.8 EUR: 48 EUR a unit,
    # 48.048 with the fee: 1000 buys 20.
    fill = filled["fill"]
    assert (fill["session"], fill["date"], fill["units"]) == (1, NEXT.isoformat(), 20)
    assert fill["price"] == pytest.approx(48.0)
    assert fill["fees"] == pytest.approx(0.96)
    assert fill["total"] == pytest.approx(960.96)
    tx = db_session.query(PortfolioTransaction).filter_by(kind="buy").one()
    assert (tx.date, tx.ticker, tx.units, tx.price, tx.fees, tx.fx_rate) == (
        NEXT,
        "ACME",
        Decimal(20),
        Decimal(60),
        Decimal("1.2"),
        Decimal("0.8"),
    )

    transactions = get(client, auth_headers, created, "/transactions")["transactions"]
    assert [(t["kind"], t["instrument"], t["rationale"], t["order_id"]) for t in transactions] == [
        ("deposit", None, None, None),
        ("buy", "ACME", "Trend up", buy["id"]),
    ]
    assert transactions[1]["amount"] == pytest.approx(960.96)

    view = get(client, auth_headers, created, "/portfolio")
    assert view["sessions_elapsed"] == 5 and view["date"] == AHEAD[4].isoformat()
    assert view["cash"] == pytest.approx(10_000 - 960.96)
    [holding] = view["holdings"]
    # Valued at the Simulation Date's close: 72 USD as traded, 57.6 EUR.
    assert (holding["instrument"], holding["symbol"], holding["name"], holding["units"]) == (
        "ACME",
        "ACME",
        "Acme Corp",
        20,
    )
    assert holding["price"] == pytest.approx(57.6)
    assert holding["value"] == pytest.approx(1152)
    assert holding["cost"] == pytest.approx(960.96)
    assert view["total_value"] == pytest.approx(10_000 - 960.96 + 1152)
    assert view["total_return_pct"] == pytest.approx((10_000 - 960.96 + 1152) / 10_000 - 1)
    # The Portfolio's index: from the Buy session's close (66) on, Cash aside.
    assert view["performance_index"] == pytest.approx(100 * 72 / 66)


def test_a_sell_fills_at_the_next_sessions_open_net_of_the_fee(
    client: TestClient, auth_headers: dict[str, str], run_jobs, db_session: Session
) -> None:
    created = start(client, auth_headers)
    run_jobs()
    placed(client, auth_headers, created, side="buy", instrument="EURO", amount=3003)
    advance(client, auth_headers, created, 5)
    # 30 EUR a unit, 30.03 with the fee: 3003 buys 100.
    assert get(client, auth_headers, created, "/portfolio")["holdings"][0]["units"] == 100

    sell = placed(client, auth_headers, created, side="sell", instrument="EURO", units=40, rationale="Take some")
    assert sell["status"] == "pending"
    advance(client, auth_headers, created, 5)

    fill = get(client, auth_headers, created, "/orders")["orders"][1]["fill"]
    assert (fill["session"], fill["units"], fill["price"]) == (6, 40, 30)
    assert fill["fees"] == pytest.approx(1.2)
    assert fill["total"] == pytest.approx(1198.8)
    view = get(client, auth_headers, created, "/portfolio")
    assert view["holdings"][0]["units"] == 60
    assert view["cash"] == pytest.approx(10_000 - 3003 + 1198.8)
    assert view["realized_gain"] == pytest.approx(1198.8 - 40 * 30.03)


def test_a_buy_beyond_the_cash_left_is_rejected(
    client: TestClient, auth_headers: dict[str, str], run_jobs
) -> None:
    created = start(client, auth_headers)
    run_jobs()

    assert order(client, auth_headers, created, side="buy", instrument="ACME", amount=10_001).status_code == 422
    placed(client, auth_headers, created, side="buy", instrument="ACME", amount=6000)
    # The pending Buy holds its amount.
    response = order(client, auth_headers, created, side="buy", instrument="EURO", amount=4001)
    assert response.status_code == 422 and "Cash" in response.json()["detail"]
    placed(client, auth_headers, created, side="buy", instrument="EURO", amount=4000)
    assert get(client, auth_headers, created, "/portfolio")["available_cash"] == 0


def test_a_buy_that_buys_no_whole_unit_is_unfilled(
    client: TestClient, auth_headers: dict[str, str], run_jobs, db_session: Session
) -> None:
    created = start(client, auth_headers)
    run_jobs()
    placed(client, auth_headers, created, side="buy", instrument="EURO", amount=20)

    advance(client, auth_headers, created, 5)

    [unfilled] = get(client, auth_headers, created, "/orders")["orders"]
    assert unfilled["status"] == "unfilled" and unfilled["fill"] is None and unfilled["note"]
    assert get(client, auth_headers, created, "/portfolio")["cash"] == 10_000


def test_a_buy_the_cash_can_no_longer_pay_for_is_reduced_to_fit(
    client: TestClient, auth_headers: dict[str, str], run_jobs, db_session: Session
) -> None:
    created = start(client, auth_headers)
    run_jobs()
    placed(client, auth_headers, created, side="buy", instrument="EURO", amount=6006)
    # Recorded past the placing rules: more than the Cash left.
    db_session.add(
        SimulationOrder(
            simulation_id=created["id"], side="buy", symbol="EURO", amount=6006, status="pending", placed_on=DAY
        )
    )
    db_session.commit()

    advance(client, auth_headers, created, 5)

    first, second = get(client, auth_headers, created, "/orders")["orders"]
    assert (first["status"], first["fill"]["units"]) == ("filled", 200)
    # 3994 left buys 133 at 30.03: never Implicit Funding.
    assert (second["status"], second["fill"]["units"], second["note"]) == (
        "filled",
        133,
        "Reduced to the units the Cash left could buy",
    )
    assert get(client, auth_headers, created, "/portfolio")["cash"] == pytest.approx(10_000 - 333 * 30.03)


def test_a_sell_of_more_units_than_held_is_rejected(
    client: TestClient, auth_headers: dict[str, str], run_jobs
) -> None:
    created = start(client, auth_headers)
    run_jobs()
    # Nothing held: no shorting.
    assert order(client, auth_headers, created, side="sell", instrument="EURO", units=1).status_code == 422
    placed(client, auth_headers, created, side="buy", instrument="EURO", amount=3003)
    # A pending Buy isn't held yet.
    assert order(client, auth_headers, created, side="sell", instrument="EURO", units=1).status_code == 422
    advance(client, auth_headers, created, 5)

    assert order(client, auth_headers, created, side="sell", instrument="EURO", units=101).status_code == 422
    placed(client, auth_headers, created, side="sell", instrument="EURO", units=60)
    # Net of the pending Sell, 40 are left.
    assert order(client, auth_headers, created, side="sell", instrument="EURO", units=41).status_code == 422
    placed(client, auth_headers, created, side="sell", instrument="EURO", units=40)


@pytest.mark.parametrize(
    "body",
    [
        {"side": "buy", "instrument": "LATE", "amount": 100},  # not eligible: not on the Radar
        {"side": "buy", "instrument": "NOPE", "amount": 100},
        {"side": "buy", "instrument": "^GSPC", "amount": 100},  # the Benchmark isn't bought
        {"side": "buy", "instrument": "ACME", "units": 1},
        {"side": "buy", "instrument": "ACME", "amount": 0},
        {"side": "sell", "instrument": "ACME", "amount": 100},
    ],
)
def test_orders_the_rules_refuse(client: TestClient, auth_headers: dict[str, str], run_jobs, body: dict) -> None:
    created = start(client, auth_headers)
    run_jobs()

    assert order(client, auth_headers, created, **body).status_code == 422


def test_a_buy_waits_for_the_simulation_dates_radar(client: TestClient, auth_headers: dict[str, str]) -> None:
    created = start(client, auth_headers)

    response = order(client, auth_headers, created, side="buy", instrument="ACME", amount=100)

    assert response.status_code == 409


def test_an_agent_must_state_its_rationale(client: TestClient, auth_headers: dict[str, str], run_jobs) -> None:
    key = client.post("/api/api-keys", json={"name": "Claude"}, headers=auth_headers).json()["key"]
    headers = {"Authorization": f"Bearer {key}"}
    created = start(client, headers)
    run_jobs()

    assert order(client, headers, created, side="buy", instrument="ACME", amount=100).status_code == 422
    assert order(client, headers, created, side="buy", instrument="ACME", amount=100, rationale=" ").status_code == 422
    assert placed(client, headers, created, side="buy", instrument="ACME", amount=100, rationale="Momentum")
    # A user's is optional.
    mine = start(client, auth_headers)
    assert placed(client, auth_headers, mine, side="buy", instrument="ACME", amount=100)["rationale"] is None


def test_a_pending_order_can_be_cancelled_before_the_clock_moves(
    client: TestClient, auth_headers: dict[str, str], run_jobs, db_session: Session
) -> None:
    created = start(client, auth_headers)
    run_jobs()
    buy = placed(client, auth_headers, created, side="buy", instrument="ACME", amount=10_000)

    cancelled = client.post(url(created, f"/orders/{buy['id']}/cancel"), headers=auth_headers)
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "cancelled"
    assert get(client, auth_headers, created, "/portfolio")["available_cash"] == 10_000
    assert client.post(url(created, f"/orders/{buy['id']}/cancel"), headers=auth_headers).status_code == 409
    assert client.post(url(created, "/orders/999/cancel"), headers=auth_headers).status_code == 404

    advance(client, auth_headers, created, 5)
    assert db_session.query(PortfolioTransaction).filter_by(kind="buy").count() == 0
    # Filled orders can't be cancelled either.
    run_jobs()
    filled = placed(client, auth_headers, created, side="buy", instrument="EURO", amount=100)
    advance(client, auth_headers, created, 5)
    assert client.post(url(created, f"/orders/{filled['id']}/cancel"), headers=auth_headers).status_code == 409


# --- The clock ---------------------------------------------------------------


def test_advancing_moves_the_date_and_queues_its_radar(
    client: TestClient, auth_headers: dict[str, str], queue_connector: InMemoryConnector
) -> None:
    created = start(client, auth_headers)
    queue_connector.jobs.clear()

    moved = advance(client, auth_headers, created, 7)

    assert moved.status_code == 200, moved.text
    assert moved.json()["sessions_elapsed"] == 7
    assert moved.json()["simulation_date"] == AHEAD[6].isoformat()
    assert moved.json()["radar"] == "pending"
    assert [(j["task_name"], j["args"]) for j in queue_connector.jobs.values()] == [
        ("asistrader.tasks.compute_simulation_radar", {"day": AHEAD[6].isoformat(), "currency": "EUR"})
    ]


@pytest.mark.parametrize("sessions", [0, 1, 4, len(AHEAD) + 1])
def test_advancing_by_less_than_a_week_or_past_the_horizon_is_rejected(
    client: TestClient, auth_headers: dict[str, str], db_session: Session, sessions: int
) -> None:
    created = start(client, auth_headers)

    assert advance(client, auth_headers, created, sessions).status_code == 422
    assert db_session.get(Simulation, created["id"]).simulation_date == DAY


def test_reaching_the_horizon_ends_the_choices(
    client: TestClient, auth_headers: dict[str, str], run_jobs, db_session: Session
) -> None:
    created = start(client, auth_headers)
    assert advance(client, auth_headers, created, len(AHEAD) - 3).status_code == 200
    # Fewer than a week left: the last step takes them all, and only them.
    assert advance(client, auth_headers, created, 2).status_code == 422

    last = advance(client, auth_headers, created, 3)

    assert last.status_code == 200
    assert last.json()["status"] == "revealing"
    assert last.json()["simulation_date"] == AHEAD[-1].isoformat()
    assert db_session.get(Simulation, created["id"]).status is SimulationStatus.REVEALING
    run_jobs()
    assert advance(client, auth_headers, created, 5).status_code == 409
    assert order(client, auth_headers, created, side="buy", instrument="ACME", amount=100).status_code == 409


def test_a_simulation_cannot_be_deleted(client: TestClient, auth_headers: dict[str, str]) -> None:
    created = start(client, auth_headers)

    assert client.delete(url(created), headers=auth_headers).status_code == 405


# --- Blind -------------------------------------------------------------------


def test_a_blind_simulation_trades_and_values_by_alias(
    client: TestClient, auth_headers: dict[str, str], run_jobs, db_session: Session
) -> None:
    created = start_blind(client, auth_headers, db_session)
    run_jobs()
    cards = {c["id"]: c for c in get(client, auth_headers, created, "/radar")["instruments"]}
    # The aliases are shuffled: ACME's card is the one with its rebased close.
    window = [d for d in DAYS if DAY - timedelta(days=400) <= d <= DAY]
    first = DAYS.index(window[0])
    acme_base = before("ACME", first) * 2 / EUR_BEFORE  # traded, in EUR
    acme = next(
        alias
        for alias, c in cards.items()
        if c["last_close"]["close"] == pytest.approx(100 * before("ACME", DAYS.index(DAY)) / before("ACME", first))
    )

    assert order(client, auth_headers, created, side="buy", instrument="ACME", amount=1000).status_code == 422
    placed(client, auth_headers, created, side="buy", instrument=acme, amount=1000, rationale="Strong")
    advance(client, auth_headers, created, 5)
    run_jobs()

    responses = [get(client, auth_headers, created, p) for p in ("/portfolio", "/orders", "/transactions")]
    view, orders, transactions = responses
    hidden = {"ACME", "EURO", "^GSPC", "Acme Corp", "USD", "US", "NASDAQ"}
    assert hidden.isdisjoint(strings(responses))
    assert view["date"] is None and view["sessions_elapsed"] == 5
    [holding] = view["holdings"]
    assert (holding["instrument"], holding["symbol"], holding["name"], holding["price_date"]) == (acme, None, None, None)
    assert holding["units"] == 20
    # Rebased like the Radar: 57.6 EUR against its base.
    assert holding["price"] == pytest.approx(100 * 57.6 / acme_base)
    assert holding["value"] == pytest.approx(1152)  # amounts in EUR are shown
    fill = orders["orders"][0]["fill"]
    assert (orders["orders"][0]["instrument"], fill["date"], fill["session"]) == (acme, None, 1)
    assert fill["price"] == pytest.approx(100 * 48 / acme_base)
    assert orders["orders"][0]["placed_date"] is None
    assert [t["date"] for t in transactions["transactions"]] == [None, None]
    assert transactions["transactions"][1]["instrument"] == acme
    assert transactions["transactions"][1]["rationale"] == "Strong"
    # The Radar shows the same rebased close.
    shown = next(c for c in get(client, auth_headers, created, "/radar")["instruments"] if c["id"] == acme)
    assert shown["last_close"]["close"] == pytest.approx(holding["price"])


# --- Nothing after the Simulation Date ----------------------------------------


def _mutate_after(market, day: date) -> None:
    """Change every bar and rate after `day`."""
    bars, fx, _ = market
    for symbol in ("ACME", "EURO", "^GSPC"):
        bars.add_bars(symbol, [Bar(d, 7.0, 7.0, 7.0, 7.0, 7.0, 1.0) for d in DAYS if d > day])
    for d in DAYS:
        if d > day:
            fx.set_rate("EUR", d, 3.0)


@pytest.mark.parametrize("mode", ["named", "blind"])
def test_placing_cancelling_and_reading_disclose_nothing_after_the_simulation_date(
    client: TestClient, auth_headers: dict[str, str], run_jobs, db_session: Session, market, mode: str
) -> None:
    created = start(client, auth_headers) if mode == "named" else start_blind(client, auth_headers, db_session)
    run_jobs()
    instrument = get(client, auth_headers, created, "/radar")["instruments"][0]["id"]

    def read() -> list[dict]:
        return [get(client, auth_headers, created, p) for p in ("", "/portfolio", "/orders", "/transactions")]

    responses = [
        placed(client, auth_headers, created, side="buy", instrument=instrument, amount=2000),
        placed(client, auth_headers, created, side="buy", instrument=instrument, amount=1000),
    ]
    responses.append(client.post(url(created, f"/orders/{responses[1]['id']}/cancel"), headers=auth_headers).json())
    first = read()
    text = json.dumps([responses, first])
    # No fill, no later date: the post-DAY opens and rates are 30, 2900, 0.8.
    assert all(o["fill"] is None for o in [*responses, *first[2]["orders"]])
    later = {d for d in ISO_DATE.findall(text) if d > DAY.isoformat()}
    # Only a Named Simulation's Horizon is later; a Blind one shows no date.
    assert later == ({"2019-09-03"} if mode == "named" else set())
    if mode == "blind":
        assert ISO_DATE.search(text) is None

    _mutate_after(market, DAY)
    assert read() == first


def test_fills_appear_only_once_the_clock_passes_and_read_nothing_beyond_it(
    client: TestClient, auth_headers: dict[str, str], run_jobs, db_session: Session, market
) -> None:
    created = start(client, auth_headers)
    run_jobs()
    placed(client, auth_headers, created, side="buy", instrument="ACME", amount=1000)
    assert get(client, auth_headers, created, "/transactions")["transactions"][1:] == []

    advance(client, auth_headers, created, 5)
    new_date = AHEAD[4]
    after = [get(client, auth_headers, created, p) for p in ("/portfolio", "/orders", "/transactions")]
    assert after[1]["orders"][0]["status"] == "filled"

    _mutate_after(market, new_date)
    assert [get(client, auth_headers, created, p) for p in ("/portfolio", "/orders", "/transactions")] == after
