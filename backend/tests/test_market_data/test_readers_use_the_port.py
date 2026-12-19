"""Measurement and Portfolio readers get their bars and Splits from the
market-data port, not from AsisTrader's tables (ADR 0005).

Each test installs fake Bars and Splits adapters holding the only market data
there is (the tables stay empty), so a reader that still queried the tables
would find nothing.
"""

from collections.abc import Iterator
from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from asistrader.market_data import Bar, wiring
from asistrader.market_data.bars.fake import FakeBars
from asistrader.market_data.splits.fake import FakeSplits
from asistrader.models.db import (
    Basket,
    BasketMember,
    Portfolio,
    PortfolioTransaction,
    Strategy,
    Ticker,
    User,
)
from asistrader.services import basket_service, portfolio_computation_service
from asistrader.services.portfolio_history_service import compute_history
from asistrader.services.strategies import draft_service

TUE, WED, THU, FRI = (date(2024, 1, d) for d in (2, 3, 4, 5))


def bar(day: date, close: float, adj_close: float | None = None) -> Bar:
    return Bar(day, close, close, close, close, adj_close, 1000.0)


@pytest.fixture
def port(fake_quotes) -> Iterator[tuple[FakeBars, FakeSplits]]:
    bars, splits = FakeBars(), FakeSplits()
    previous = wiring.install(
        replace(wiring.current(), bars=wiring.shared(bars), splits=wiring.shared(splits))
    )
    yield bars, splits
    wiring.install(previous)


def test_a_basket_index_chains_the_ports_adjusted_closes(db_session: Session, port, sample_user: User) -> None:
    bars, _ = port
    db_session.add_all([Ticker(symbol="AAA"), Ticker(symbol="BBB")])
    basket = Basket(kind="curated", name="Both", members=[BasketMember(ticker="AAA"), BasketMember(ticker="BBB")])
    db_session.add(basket)
    db_session.commit()
    # Raw closes would read as flat; the adjusted ones rise 10% then 20%.
    bars.add_bars("AAA", [bar(TUE, 50.0, 100.0), bar(WED, 50.0, 110.0)])
    bars.add_bars("BBB", [bar(TUE, 50.0, 100.0), bar(WED, 50.0, 120.0)])

    dates, levels = basket_service.get_basket_index(db_session, sample_user.id, basket.id, TUE)

    assert dates == [TUE, WED]
    assert levels == pytest.approx([100.0, 115.0])


def _portfolio(db: Session, user: User) -> Portfolio:
    db.add(Ticker(symbol="AAA", currency="USD"))
    portfolio = Portfolio(user_id=user.id, name="US", currency="USD")
    db.add(portfolio)
    db.commit()
    # 10 units at 120 before a 2-for-1 split on Thursday.
    db.add(
        PortfolioTransaction(
            portfolio_id=portfolio.id, kind="buy", date=TUE, ticker="AAA",
            units=Decimal(10), price=Decimal(120), fees=Decimal(0),
        )
    )
    db.commit()
    return portfolio


def test_portfolio_value_uses_the_ports_raw_closes_and_splits(
    db_session: Session, port, sample_user: User
) -> None:
    bars, splits = port
    portfolio = _portfolio(db_session, sample_user)
    # Split-adjusted raw closes; the adjusted close must never be used.
    bars.add_bars("AAA", [bar(TUE, 60.0, 1.0), bar(WED, 61.0, 1.0), bar(THU, 62.0, 1.0)])
    splits.add_split("AAA", THU, 2)

    summary = portfolio_computation_service.compute_summary(db_session, portfolio, as_of=FRI)

    [holding] = summary.holdings
    assert holding.units == 20.0
    assert holding.last_price == 62.0
    assert holding.last_price_date == THU
    assert summary.portfolio_value == pytest.approx(1240.0)
    assert summary.invested == pytest.approx(1200.0)

    history = compute_history(db_session, portfolio, end=FRI)
    assert history.dates == [TUE, WED, THU, FRI]
    assert history.portfolio_value == pytest.approx([1200.0, 1220.0, 1240.0, 1240.0])


def test_the_radar_reads_closes_from_the_port(client: TestClient, port, auth_headers) -> None:
    bars, _ = port
    bars.add_bars("AAA", [bar(TUE, 10.0, 9.0), bar(WED, 11.0, None)])

    response = client.post(
        "/api/market-data/bulk",
        json={"symbols": ["AAA", "ZZZ"], "start_date": "2024-01-01"},
        headers=auth_headers,
    )

    assert response.json()["data"] == {
        "AAA": {"dates": ["2024-01-02", "2024-01-03"], "close": [10.0, 11.0], "adj_close": [9.0, None]},
        "ZZZ": {"dates": [], "close": [], "adj_close": []},
    }


def test_benchmarks_read_an_index_instruments_bars_from_the_port(
    client: TestClient, port, auth_headers
) -> None:
    bars, _ = port
    bars.add_bars("^IDX", [bar(TUE, 4000.0, 4000.0), bar(WED, 4010.0, 4010.0)])

    response = client.post(
        "/api/benchmarks/bulk",
        json={"symbols": ["^IDX"], "start_date": "2024-01-03"},
        headers=auth_headers,
    )

    assert response.json() == {
        "data": {
            "^IDX": [
                {"benchmark": "^IDX", "date": "2024-01-03", "open": 4010.0, "high": 4010.0,
                 "low": 4010.0, "close": 4010.0, "volume": 1000.0}
            ]
        },
        "errors": {},
    }


def test_the_market_data_endpoint_reads_bars_and_bounds_from_the_port(
    client: TestClient, port, auth_headers
) -> None:
    bars, _ = port
    bars.add_bars("AAA", [bar(TUE, 10.0), bar(WED, 11.0), bar(THU, 12.0)])

    response = client.get(
        "/api/market-data/AAA", params={"start_date": "2024-01-03"}, headers=auth_headers
    ).json()

    assert [row["close"] for row in response["data"]] == [11.0, 12.0]
    assert (response["earliest_date"], response["latest_date"]) == ("2024-01-02", "2024-01-04")


def test_a_strategy_draft_reads_its_bars_from_the_port(db_session: Session, port) -> None:
    bars, _ = port
    db_session.add(Ticker(symbol="AAA"))
    strategy = Strategy(id=7, name="HED", params={"engine": "historical_expected_days"})
    db_session.add(strategy)
    db_session.commit()
    bars.add_bars("AAA", [bar(TUE, 10.0)])

    payload = draft_service.draft_trade(db_session, strategy, {"ticker": "AAA"})

    # The one bar is found (no "No market data" failure) but is too little history.
    assert payload["last_bar_date"] == TUE.isoformat()
    assert payload["confident"] is False
