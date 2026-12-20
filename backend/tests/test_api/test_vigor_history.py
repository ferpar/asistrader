"""The ranked Vigor history endpoints: BCR (visible Baskets and Benchmarks)
and TTRR (a Portfolio's Holdings), read from the stored Vigor history.

Reads compute nothing (ADR 0008): the tests store the history first, as the
worker's refresh does, and check that a read serves only what is stored."""

from datetime import date, timedelta
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from asistrader import market_data
from asistrader.auth.jwt import create_access_token
from asistrader.auth.password import hash_password
from asistrader.models.db import (
    Basket,
    BasketMember,
    Benchmark,
    BenchmarkMarketData,
    MarketData,
    Portfolio,
    PortfolioTransaction,
    Ticker,
    User,
    VigorSeries,
)
from asistrader.services import basket_service
from asistrader.services.daily_series import business_days
from asistrader.services.vigor import basket_vigor, instrument_vigor
from asistrader.services.vigor import history
from asistrader.services.vigor.history import competition_ranks

pytestmark = pytest.mark.usefixtures("signed_in")

TODAY = date.today()
END = history.last_finished_day()
DAYS = list(business_days(TODAY - timedelta(days=600), END))
YEAR = list(business_days(END - timedelta(days=history.BACKFILL_DAYS), END))


def path(daily: float, wobble: float = 0.0) -> list[float]:
    return [100 * daily**i * (1 + wobble * ((i % 7) - 3)) for i in range(len(DAYS))]


UP = path(1.002, 0.004)
DOWN = path(0.998, 0.004)
SWING = [100 * (1 + 0.1 * ((i // 40) % 2 and -1 or 1) * (i % 40) / 40) for i in range(len(DAYS))]


def seed(db: Session, symbol: str, closes: list[float]) -> None:
    db.add(Ticker(symbol=symbol, name=f"{symbol} Inc", currency="USD"))
    db.add_all(
        MarketData(ticker=symbol, date=d, open=c, high=c, low=c, close=c, adj_close=c, volume=0)
        for d, c in zip(DAYS, closes)
    )
    db.commit()


def make_basket(db: Session, name: str, members: list[str], owner: User | None = None) -> int:
    b = Basket(
        kind="personal" if owner else "curated",
        owner_user_id=owner.id if owner else None,
        name=name,
        slug=None if owner else name.lower(),
        members=[BasketMember(ticker=s) for s in members],
    )
    db.add(b)
    db.commit()
    return b.id


def make_user(db: Session) -> User:
    other = User(email="other@example.com", hashed_password=hash_password("x"))
    db.add(other)
    db.commit()
    return other


def trade(pid: int, kind: str, symbol: str, i: int, closes: list[float]) -> PortfolioTransaction:
    return PortfolioTransaction(
        portfolio_id=pid, kind=kind, date=DAYS[i], ticker=symbol, units=10, price=closes[i], fees=0, fx_rate=1
    )


def store_history(db: Session) -> None:
    """What the worker's hourly run does: bring every series up to date."""
    history.refresh(db)
    db.expire_all()


def assert_ranked(body: dict) -> None:
    """Every day's ranks are the competition ranks of that day's Vigor."""
    for i in range(len(body["dates"])):
        day = {s["kind"] + s["key"]: s["vigor"][i] for s in body["series"]}
        ranks = competition_ranks(day)
        assert {s["kind"] + s["key"]: s["rank"][i] for s in body["series"]} == ranks


@pytest.fixture
def bcr(db_session: Session, sample_user: User) -> dict:
    seed(db_session, "UPP", UP)
    seed(db_session, "DWN", DOWN)
    seed(db_session, "SWG", SWING)
    db_session.add(Benchmark(symbol="^IDX", name="Index"))
    db_session.add_all(
        BenchmarkMarketData(benchmark="^IDX", date=d, open=c, high=c, low=c, close=c, volume=0)
        for d, c in zip(DAYS, SWING)
    )
    db_session.commit()
    baskets = {
        "up": make_basket(db_session, "Up", ["UPP"]),
        "down": make_basket(db_session, "Down", ["DWN"]),
        "mine": make_basket(db_session, "Mine", ["UPP"], owner=sample_user),
        "theirs": make_basket(db_session, "Theirs", ["SWG"], owner=make_user(db_session)),
    }
    store_history(db_session)
    return baskets


def test_bcr_ranks_visible_baskets_and_benchmarks_day_by_day(
    client: TestClient, db_session: Session, bcr: dict
) -> None:
    response = client.get("/api/vigor/history/baskets")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["end"] == END.isoformat()
    assert body["dates"] == [d.isoformat() for d in YEAR]
    keys = [(s["kind"], s["key"], s["name"]) for s in body["series"]]
    # Curated first, then Personal, by name; then the Benchmarks.
    assert keys == [
        ("basket", str(bcr["down"]), "Down"),
        ("basket", str(bcr["up"]), "Up"),
        ("basket", str(bcr["mine"]), "Mine"),
        ("benchmark", "^IDX", "Index"),
    ]
    assert all(s["through"] == END.isoformat() for s in body["series"])
    assert not any(s["pending"] for s in body["series"])
    assert_ranked(body)

    series = {s["key"]: s for s in body["series"]}
    # Same members, same Vigor: a tie shares the best rank.
    assert series[str(bcr["up"])]["vigor"] == series[str(bcr["mine"])]["vigor"]
    tied = series[str(bcr["up"])]["rank"][-1]
    assert series[str(bcr["mine"])]["rank"][-1] == tied
    # ... and the next rank skips past them.
    assert tied + 1 not in {s["rank"][-1] for s in body["series"]}
    assert sorted(s["rank"][-1] for s in body["series"]) in ([1, 1, 3, 4], [1, 2, 2, 4], [1, 2, 3, 3])


def test_bcr_reads_what_the_live_vigor_says(client: TestClient, db_session: Session, sample_user: User, bcr: dict) -> None:
    body = client.get("/api/vigor/history/baskets").json()
    series = {s["key"]: s for s in body["series"]}
    for i in (0, 100, len(YEAR) - 1):
        day = YEAR[i]
        live = basket_vigor(db_session, sample_user.id, as_of=day)
        assert series[str(bcr["up"])]["vigor"][i] == live[bcr["up"]].vigor.score
        idx = instrument_vigor(market_data.bars(db_session), ["^IDX"], as_of=day)["^IDX"]
        assert series["^IDX"]["vigor"][i] == idx.vigor.score


def test_bcr_never_shows_another_users_basket(
    client: TestClient, db_session: Session, bcr: dict
) -> None:
    body = client.get("/api/vigor/history/baskets").json()
    assert str(bcr["theirs"]) not in {s["key"] for s in body["series"]}

    # Its owner sees it.
    other = db_session.get(Basket, bcr["theirs"]).owner_user_id
    token = create_access_token(other, "other@example.com")
    theirs = client.get("/api/vigor/history/baskets", headers={"Authorization": f"Bearer {token}"}).json()
    keys = {s["key"] for s in theirs["series"]}
    assert str(bcr["theirs"]) in keys
    assert str(bcr["mine"]) not in keys


def test_a_read_computes_nothing(client: TestClient, db_session: Session, sample_user: User) -> None:
    """Nothing stored yet: the read stores nothing and reports every series
    pending, without Vigor or rank."""
    seed(db_session, "UPP", UP)
    make_basket(db_session, "Up", ["UPP"])

    with patch.object(history, "refresh", side_effect=AssertionError("a read refreshed")):
        body = client.get("/api/vigor/history/baskets").json()

    assert db_session.scalars(select(VigorSeries)).all() == []
    assert body["dates"] == []
    [up] = body["series"]
    assert up["pending"] is True
    assert up["through"] is None
    assert up["vigor"] == up["rank"] == []


def test_bcr_serves_a_changed_basket_as_stored_until_its_refresh_runs(
    client: TestClient, db_session: Session, sample_user: User, bcr: dict
) -> None:
    before = client.get("/api/vigor/history/baskets").json()
    stored = next(s for s in before["series"] if s["key"] == str(bcr["mine"]))
    basket_service.add_member(db_session, sample_user.id, bcr["mine"], "DWN")

    # Its inputs changed, but the read doesn't recompute it.
    with patch.object(history, "refresh", side_effect=AssertionError("a read refreshed")):
        unchanged = client.get("/api/vigor/history/baskets").json()
    assert next(s for s in unchanged["series"] if s["key"] == str(bcr["mine"])) == stored

    store_history(db_session)
    after = client.get("/api/vigor/history/baskets").json()
    mine = next(s for s in after["series"] if s["key"] == str(bcr["mine"]))
    assert mine["vigor"] != stored["vigor"]
    live = basket_vigor(db_session, sample_user.id, as_of=END)[bcr["mine"]]
    assert mine["vigor"][-1] == live.vigor.score
    assert_ranked(after)


def test_the_window_narrows_the_days(client: TestClient, bcr: dict) -> None:
    start, end = YEAR[10], YEAR[20]
    body = client.get(
        "/api/vigor/history/baskets", params={"start": start.isoformat(), "end": end.isoformat()}
    ).json()
    assert body["dates"] == [d.isoformat() for d in YEAR[10:21]]
    assert all(len(s["vigor"]) == len(s["rank"]) == 11 for s in body["series"])

    # Days without a finished session are capped.
    future = client.get("/api/vigor/history/baskets", params={"end": (TODAY + timedelta(days=9)).isoformat()})
    assert future.json()["end"] == END.isoformat()

    backwards = client.get(
        "/api/vigor/history/baskets", params={"start": end.isoformat(), "end": start.isoformat()}
    )
    assert backwards.status_code == 422


def test_ttrr_ranks_the_portfolios_current_holdings(
    client: TestClient, db_session: Session, sample_user: User
) -> None:
    seed(db_session, "UPP", UP)
    seed(db_session, "DWN", DOWN)
    seed(db_session, "SWG", SWING)
    p = Portfolio(user_id=sample_user.id, name="Main", currency="USD")
    db_session.add(p)
    db_session.flush()
    db_session.add_all(
        [
            trade(p.id, "buy", "UPP", 50, UP),
            trade(p.id, "buy", "DWN", 50, DOWN),
            trade(p.id, "buy", "SWG", 60, SWING),
            trade(p.id, "sell", "DWN", 200, DOWN),
        ]
    )
    db_session.commit()
    store_history(db_session)

    response = client.get(f"/api/vigor/history/portfolios/{p.id}")
    assert response.status_code == 200, response.text
    body = response.json()

    assert [(s["kind"], s["key"], s["name"]) for s in body["series"]] == [
        ("instrument", "SWG", "SWG Inc"),
        ("instrument", "UPP", "UPP Inc"),
    ]
    assert body["dates"] == [d.isoformat() for d in YEAR]
    assert_ranked(body)
    bars = market_data.bars(db_session)
    for s in body["series"]:
        live = instrument_vigor(bars, [s["key"]], as_of=END)[s["key"]]
        assert s["vigor"][-1] == live.vigor.score


def test_ttrr_of_another_users_portfolio_is_not_found(client: TestClient, db_session: Session) -> None:
    seed(db_session, "UPP", UP)
    other = make_user(db_session)
    p = Portfolio(user_id=other.id, name="Theirs", currency="USD")
    db_session.add(p)
    db_session.flush()
    db_session.add(trade(p.id, "buy", "UPP", 50, UP))
    db_session.commit()

    assert client.get(f"/api/vigor/history/portfolios/{p.id}").status_code == 404
    assert client.get("/api/vigor/history/portfolios/9999").status_code == 404
