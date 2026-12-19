"""Every sync AsisTrader triggers goes through the Coverage port (`track`).

ADR 0005: the login sync, the page-load syncs (tickers, benchmarks, FX), the
Sync button, adding a Basket member, Portfolio Buys and CSV imports, and the
FX fills during a read all ask the market-data port to track their data,
never a sync of their own. Each test installs a fake Coverage adapter, drives
one trigger at the HTTP seam and checks what was tracked. Endpoints answer
in the shape they always have.
"""

from collections.abc import Iterator
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from asistrader.market_data import Bar, wiring
from asistrader.market_data.coverage.fake import FakeCoverage
from asistrader.market_data.instruments.fake import FakeInstruments
from asistrader.models.db import (
    Basket,
    BasketMember,
    Benchmark,
    Portfolio,
    PortfolioTransaction,
    Ticker,
    Trade,
    TradeStatus,
    User,
)

pytestmark = pytest.mark.usefixtures("signed_in")

RADAR_DAYS = 400


def _weekdays_ago(days: int) -> list[date]:
    """Two consecutive weekdays, the first about `days` ago."""
    first = date.today() - timedelta(days=days)
    while first.weekday() >= 4:
        first += timedelta(days=1)
    return [first, first + timedelta(days=1)]


def bar(day: date, close: float) -> Bar:
    return Bar(day, close, close, close, close, close, 0.0)


@pytest.fixture
def tracked_market(fake_coverage: FakeCoverage, fake_instruments: FakeInstruments) -> Iterator[FakeCoverage]:
    """The fake Coverage tracking into the Bars the app reads, so what it
    tracks is readable straight away; the market knows RHM.DE and VOO."""
    previous = wiring.install(replace(wiring.current(), bars=wiring.shared(fake_coverage.bars)))
    for symbol in ("RHM.DE", "VOO"):
        fake_instruments.add(symbol, currency="USD")
    yield fake_coverage
    wiring.install(previous)


# ── Login and page-load syncs, the Sync button ──


def test_the_login_sync_tracks_the_users_currencies_tickers_basket_members_and_benchmarks(
    client: TestClient, db_session: Session, sample_user: User, fake_coverage: FakeCoverage
) -> None:
    db_session.add_all(
        [Ticker(symbol="MTS.MC", currency="EUR"), Ticker(symbol="CUR", currency="USD"), Benchmark(symbol="^STOXX50E")]
    )
    db_session.commit()
    db_session.add_all(
        [
            Trade(
                ticker="MTS.MC", status=TradeStatus.OPEN, amount=1000.0, units=10,
                entry_price=100.0, date_planned=date(2025, 1, 15), user_id=sample_user.id,
            ),
            Basket(kind="curated", name="Curated", slug="curated", members=[BasketMember(ticker="CUR")]),
        ]
    )
    db_session.commit()

    response = client.post("/api/auth/bootstrap-sync")

    assert response.status_code == 200
    since = date(2025, 1, 1)  # the earliest Trade, less two weeks
    assert fake_coverage.calls == [
        ((), ("EUR", "USD"), since),
        (("MTS.MC",), (), since),
        (("CUR",), (), date.today() - timedelta(days=RADAR_DAYS)),
        (("^STOXX50E",), (), since),
    ]


def test_the_ticker_sync_tracks_every_ticker_by_default(
    client: TestClient, db_session: Session, fake_coverage: FakeCoverage
) -> None:
    db_session.add_all([Ticker(symbol="KO", currency="USD"), Ticker(symbol="ASML", currency="EUR")])
    db_session.commit()

    response = client.post("/api/market-data/sync-all", json={"start_date": "2024-01-02"})

    assert response.status_code == 200
    [(symbols, currencies, since)] = fake_coverage.calls
    assert sorted(symbols) == ["ASML", "KO"] and currencies == () and since == date(2024, 1, 2)
    assert response.json()["results"] == {"KO": 0, "ASML": 0}


def test_the_sync_button_answers_with_rows_stored_and_currencies_tracked(
    client: TestClient, db_session: Session, fake_coverage: FakeCoverage
) -> None:
    fake_coverage.list_instrument("KO", [bar(date(2024, 1, 2), 60.0), bar(date(2024, 1, 3), 61.0)])
    fake_coverage.list_instrument("BAD")
    fake_coverage.fail("BAD")

    response = client.post(
        "/api/market-data/sync-all", json={"start_date": "2024-01-02", "symbols": ["KO", "BAD", "NEW"]}
    )

    assert fake_coverage.calls == [(("KO", "BAD", "NEW"), (), date(2024, 1, 2))]
    assert response.json() == {
        "results": {"KO": 2, "BAD": 0, "NEW": 0},
        "total_rows": 2,
        "skipped": ["NEW"],
        "errors": {"BAD": "source unavailable"},
        "fx": {"results": {}, "total_rows": 0, "skipped": ["USD"], "errors": {}},
    }


def test_the_benchmark_sync_tracks_benchmarks(
    client: TestClient, db_session: Session, fake_coverage: FakeCoverage
) -> None:
    db_session.add(Benchmark(symbol="^GSPC"))
    db_session.commit()

    response = client.post("/api/benchmarks/sync-all", json={"start_date": "2024-01-02", "symbols": ["^GSPC"]})

    assert response.status_code == 200
    assert fake_coverage.calls == [(("^GSPC",), (), date(2024, 1, 2))]
    assert response.json()["skipped"] == ["^GSPC"]


def test_the_fx_sync_tracks_currencies(client: TestClient, fake_coverage: FakeCoverage) -> None:
    fake_coverage.list_rate("EUR", date(2026, 5, 4), 1.1)

    response = client.post("/api/fx/sync", json={"currencies": ["EUR", "GBP", "USD"], "start_date": "2026-05-01"})

    assert fake_coverage.calls == [((), ("EUR", "GBP", "USD"), date(2026, 5, 1))]
    assert response.json() == {
        "results": {"EUR": 1, "GBP": 0},
        "total_rows": 1,
        "skipped": ["GBP", "USD"],
        "errors": {},
    }


# ── Adding an instrument ──


def test_adding_a_basket_member_tracks_it_and_shows_its_history_straight_away(
    client: TestClient, tracked_market: FakeCoverage
) -> None:
    days = _weekdays_ago(30)
    tracked_market.list_instrument("RHM.DE", [bar(days[0], 600.0), bar(days[1], 660.0)])
    basket = client.post("/api/baskets", json={"name": "Defence"}).json()

    response = client.post(f"/api/baskets/{basket['id']}/members", json={"symbol": "rhm.de"})

    assert response.status_code == 201
    assert tracked_market.calls == [(("RHM.DE",), (), date.today() - timedelta(days=RADAR_DAYS))]
    index = client.get(f"/api/baskets/{basket['id']}/index", params={"start_date": days[0].isoformat()}).json()
    assert index["dates"] == [d.isoformat() for d in days]
    assert index["close"][-1] == pytest.approx(110.0)


def test_a_portfolio_buy_of_a_new_ticker_tracks_it_and_shows_its_history_straight_away(
    client: TestClient, tracked_market: FakeCoverage
) -> None:
    tracked_market.list_instrument("VOO", [bar(date(2024, 1, 3), 500.0)])
    pid = client.post("/api/portfolios", json={"name": "US", "currency": "USD"}).json()["portfolio"]["id"]

    response = client.post(
        f"/api/portfolios/{pid}/transactions",
        json={"kind": "buy", "date": "2024-01-03", "ticker": "voo", "units": 0.5, "price": 480},
    )

    assert response.status_code == 201
    assert tracked_market.calls == [(("VOO",), (), date(2023, 12, 20))]
    holding = client.get(f"/api/portfolios/{pid}/summary").json()["holdings"][0]
    assert holding["last_price"] == 500.0


def test_a_csv_import_tracks_its_new_tickers(client: TestClient, tracked_market: FakeCoverage) -> None:
    tracked_market.list_instrument("VOO", [bar(date(2024, 1, 3), 500.0)])
    pid = client.post("/api/portfolios", json={"name": "US", "currency": "USD"}).json()["portfolio"]["id"]

    response = client.post(
        f"/api/portfolios/{pid}/transactions/import",
        json={"csv": "date,ticker,units,price,fees\n2024-01-03,VOO,1,480,0\n"},
    )

    assert response.status_code == 200, response.text
    assert tracked_market.calls == [(("VOO",), (), date(2023, 12, 20))]


# ── FX fills during a read ──


@pytest.fixture
def eur_holding_in_a_usd_portfolio(db_session: Session, sample_user: User) -> int:
    """A Portfolio whose valuation needs EUR rates no one has tracked."""
    db_session.add(Ticker(symbol="SAP.DE", currency="EUR", price_hint=2))
    portfolio = Portfolio(user_id=sample_user.id, name="Broker", currency="USD")
    db_session.add(portfolio)
    db_session.commit()
    db_session.add(
        PortfolioTransaction(
            portfolio_id=portfolio.id, kind="buy", date=date(2024, 6, 10), ticker="SAP.DE",
            units=Decimal("3"), price=Decimal("170"), fees=Decimal("0"), fx_rate=Decimal("1.08"),
        )
    )
    db_session.commit()
    return portfolio.id


@pytest.mark.parametrize("read", ["summary", "history"])
def test_a_portfolio_read_missing_an_fx_rate_tracks_its_currencies(
    read: str, client: TestClient, fake_coverage: FakeCoverage, eur_holding_in_a_usd_portfolio: int
) -> None:
    client.get(f"/api/portfolios/{eur_holding_in_a_usd_portfolio}/{read}")

    assert ((), ("EUR", "USD"), date(2024, 5, 27)) in fake_coverage.calls


@pytest.mark.parametrize("path", ["/api/fund/events", "/api/irr/analysis"])
def test_fund_and_irr_reads_track_the_users_currencies(
    path: str, client: TestClient, db_session: Session, sample_user: User, fake_coverage: FakeCoverage
) -> None:
    db_session.add(Ticker(symbol="MTS.MC", currency="EUR"))
    db_session.commit()
    db_session.add(
        Trade(
            ticker="MTS.MC", status=TradeStatus.PLAN, amount=1000.0, units=10,
            entry_price=100.0, date_planned=date(2025, 1, 15), user_id=sample_user.id,
        )
    )
    db_session.commit()

    response = client.get(path)

    assert response.status_code == 200
    assert ((), ("EUR", "USD"), date(2025, 1, 1)) in fake_coverage.calls
