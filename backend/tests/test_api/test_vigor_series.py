"""Vigor of the other series: Basket Indexes, Benchmarks and a Portfolio's
Performance Index, by the same formula, bounds and window as instruments.

Bars are seeded in the test database (the default Yahoo adapter reads them)
on every business day, so a one-member Basket Index and a one-Holding
Performance Index are the instrument's closes rescaled: Vigor is scale-free,
so all three must score the same.
"""

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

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
)
from asistrader.services.daily_series import business_days
from asistrader import market_data
from asistrader.services.vigor import VIGOR_WINDOW_DAYS, instrument_vigor, portfolio_vigor, series_vigor

pytestmark = pytest.mark.usefixtures("signed_in")

TODAY = date.today()
DAYS = list(business_days(TODAY - timedelta(days=600), TODAY - timedelta(days=1)))


def path(daily: float, wobble: float = 0.0) -> list[float]:
    """Closes from 100 rising by `daily` per business day, with a 7-day wobble."""
    return [100 * daily**i * (1 + wobble * ((i % 7) - 3)) for i in range(len(DAYS))]


UP = path(1.002, 0.004)
DOWN = path(0.998, 0.004)


def seed(db: Session, symbol: str, closes: list[float]) -> None:
    db.add(Ticker(symbol=symbol, currency="USD"))
    db.add_all(
        MarketData(ticker=symbol, date=d, open=c, high=c, low=c, close=c, adj_close=c, volume=0)
        for d, c in zip(DAYS, closes)
    )
    db.commit()


def basket(db: Session, name: str, members: list[str], owner: User | None = None) -> int:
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


def scores(response) -> dict[str, float | None]:
    assert response.status_code == 200, response.text
    return {key: v["score"] for key, v in response.json()["data"].items()}


def test_series_vigor_reads_only_the_window_ending_on_its_day() -> None:
    points = list(zip(DAYS, UP))
    today = series_vigor(points)
    assert today.as_of == DAYS[-1]
    # A past day sees only its own window: as if the later points weren't there.
    past = DAYS[-60]
    assert series_vigor(points, past) == series_vigor(points[: len(DAYS) - 59], past)
    assert series_vigor(points, past).as_of == past
    # Points before the window change nothing.
    start = TODAY - timedelta(days=VIGOR_WINDOW_DAYS)
    assert series_vigor([(d, v) for d, v in points if d >= start]) == today


def test_series_vigor_is_scale_free() -> None:
    points = list(zip(DAYS, UP))
    assert series_vigor(points).vigor.score == pytest.approx(
        series_vigor([(d, v * 3.7) for d, v in points]).vigor.score
    )


def test_series_vigor_of_nothing_has_no_score() -> None:
    result = series_vigor([])
    assert result.as_of is None
    assert result.vigor.score is None


def test_a_one_member_basket_scores_as_its_member(client: TestClient, db_session: Session) -> None:
    seed(db_session, "UPP", UP)
    seed(db_session, "DWN", DOWN)
    up_id = basket(db_session, "Up", ["UPP"])
    down_id = basket(db_session, "Down", ["DWN"])

    baskets = scores(client.get("/api/vigor/baskets"))
    instruments = scores(client.post("/api/vigor", json={"symbols": ["UPP", "DWN"]}))

    assert baskets[str(up_id)] == pytest.approx(instruments["UPP"])
    assert baskets[str(down_id)] == pytest.approx(instruments["DWN"])
    assert baskets[str(up_id)] > baskets[str(down_id)]


def test_a_basket_scores_on_its_index_with_its_breakdown(client: TestClient, db_session: Session) -> None:
    seed(db_session, "UPP", UP)
    seed(db_session, "DWN", DOWN)
    both = basket(db_session, "Both", ["UPP", "DWN"])
    empty = basket(db_session, "Empty", [])

    data = client.get("/api/vigor/baskets").json()["data"]
    mixed = data[str(both)]
    assert mixed["as_of"] == DAYS[-1].isoformat()
    assert sum(m["contribution"] for m in mixed["metrics"]) == pytest.approx(mixed["score"])
    assert data[str(empty)]["score"] is None


def test_only_visible_baskets_are_scored(client: TestClient, db_session: Session) -> None:
    seed(db_session, "UPP", UP)
    other = User(email="other@example.com", hashed_password=hash_password("x"))
    db_session.add(other)
    db_session.commit()
    hidden = basket(db_session, "Theirs", ["UPP"], owner=other)
    shown = basket(db_session, "Curated", ["UPP"])

    data = scores(client.get("/api/vigor/baskets"))
    assert str(shown) in data
    assert str(hidden) not in data


def test_a_benchmark_scores_on_its_closes(client: TestClient, db_session: Session) -> None:
    seed(db_session, "UPP", UP)
    db_session.add(Benchmark(symbol="^IDX", name="Index"))
    db_session.add_all(
        BenchmarkMarketData(benchmark="^IDX", date=d, open=c, high=c, low=c, close=c, volume=0)
        for d, c in zip(DAYS, UP)
    )
    db_session.commit()

    data = scores(client.post("/api/vigor", json={"symbols": ["^IDX", "UPP"]}))
    assert data["^IDX"] == pytest.approx(data["UPP"])


def buy(db: Session, owner_id: int, symbol: str, day: date, price: float) -> int:
    portfolio = Portfolio(user_id=owner_id, name=f"P {symbol}", currency="USD")
    db.add(portfolio)
    db.flush()
    db.add(
        PortfolioTransaction(
            portfolio_id=portfolio.id,
            kind="buy",
            date=day,
            ticker=symbol,
            units=10,
            price=price,
            fees=0,
            fx_rate=1,
        )
    )
    db.commit()
    return portfolio.id


def test_a_one_holding_portfolio_scores_as_its_holding(
    client: TestClient, db_session: Session, sample_user: User
) -> None:
    seed(db_session, "UPP", UP)
    pid = buy(db_session, sample_user.id, "UPP", DAYS[0], UP[0])

    response = client.get(f"/api/vigor/portfolios/{pid}")
    assert response.status_code == 200, response.text
    portfolio = response.json()
    instrument = scores(client.post("/api/vigor", json={"symbols": ["UPP"]}))["UPP"]
    assert portfolio["score"] == pytest.approx(instrument)
    assert portfolio["as_of"] == DAYS[-1].isoformat()


def test_a_flat_last_session_is_kept(client: TestClient, db_session: Session, sample_user: User) -> None:
    # The last real session closes exactly where the one before did.
    flat_end = UP[:-1] + [UP[-2]]
    seed(db_session, "FLT", flat_end)
    pid = buy(db_session, sample_user.id, "FLT", DAYS[0], flat_end[0])

    portfolio = client.get(f"/api/vigor/portfolios/{pid}").json()
    instrument = client.post("/api/vigor", json={"symbols": ["FLT"]}).json()["data"]["FLT"]
    assert portfolio["as_of"] == DAYS[-1].isoformat()
    assert portfolio["score"] == pytest.approx(instrument["score"])


def test_a_portfolio_on_a_past_day_ends_on_that_days_last_session(
    db_session: Session, sample_user: User
) -> None:
    seed(db_session, "UPP", UP)
    pid = buy(db_session, sample_user.id, "UPP", DAYS[0], UP[0])
    friday = next(d for d in reversed(DAYS[:-30]) if d.weekday() == 4)
    saturday = friday + timedelta(days=1)

    past = portfolio_vigor(db_session, sample_user.id, pid, as_of=saturday)
    instrument = instrument_vigor(market_data.bars(db_session), ["UPP"], as_of=saturday)["UPP"]
    assert past.as_of == friday
    assert past.vigor.score == pytest.approx(instrument.vigor.score)


def test_a_portfolio_without_bars_has_no_vigor(client: TestClient, db_session: Session, sample_user: User) -> None:
    db_session.add(Ticker(symbol="NEW", currency="USD"))
    db_session.commit()
    pid = buy(db_session, sample_user.id, "NEW", DAYS[-5], 10.0)
    data = client.get(f"/api/vigor/portfolios/{pid}").json()
    assert data["score"] is None
    assert data["as_of"] is None


def test_a_portfolio_scores_on_its_performance_index(
    client: TestClient, db_session: Session, sample_user: User
) -> None:
    seed(db_session, "UPP", UP)
    seed(db_session, "DWN", DOWN)
    up = buy(db_session, sample_user.id, "UPP", DAYS[0], UP[0])
    down = buy(db_session, sample_user.id, "DWN", DAYS[0], DOWN[0])

    history = client.get(f"/api/portfolios/{up}/history").json()
    # The index runs to today at the last close; Vigor's ends on the last session.
    expected = series_vigor(
        [
            (date.fromisoformat(d), v)
            for d, v in zip(history["dates"], history["performance_index"])
            if date.fromisoformat(d) <= DAYS[-1]
        ]
    )
    up_vigor = client.get(f"/api/vigor/portfolios/{up}").json()
    assert up_vigor["score"] == pytest.approx(expected.vigor.score)
    assert up_vigor["score"] > client.get(f"/api/vigor/portfolios/{down}").json()["score"]


def test_another_users_portfolio_is_not_found(client: TestClient, db_session: Session) -> None:
    other = User(email="other@example.com", hashed_password=hash_password("x"))
    db_session.add(other)
    db_session.commit()
    seed(db_session, "UPP", UP)
    pid = buy(db_session, other.id, "UPP", DAYS[0], UP[0])
    assert client.get(f"/api/vigor/portfolios/{pid}").status_code == 404
    # The owner sees it.
    token = create_access_token(other.id, other.email)
    owner = client.get(f"/api/vigor/portfolios/{pid}", headers={"Authorization": f"Bearer {token}"})
    assert owner.status_code == 200
