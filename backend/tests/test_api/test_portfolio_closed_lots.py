"""Portfolio API: Closed Lots, the parts of Lots that Sells consumed.

A Sell consumes the oldest Lots first (FIFO); each Lot, or part of one, it
consumes is a Closed Lot with its cost, its share of the Sell's proceeds net
of fees, and its Realized Gain. The summary lists them in replay order (Sell
by Sell, oldest Lot first), so the Closed Lots of a Sell add up to that Sell's
result and all of them add up to the Realized Gain KPI.

Tests stay at the HTTP seam: seed tickers, closes and split events directly
and assert only on what the API returns.
"""

from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from asistrader.models.db import MarketData, Ticker, TickerSplit

pytestmark = pytest.mark.usefixtures("signed_in")


def _seed_ticker(
    db: Session,
    symbol: str,
    closes: dict[date, float],
    splits: dict[date, float] | None = None,
) -> None:
    db.add(Ticker(symbol=symbol, currency="USD", price_hint=2))
    db.add_all(
        MarketData(ticker=symbol, date=d, open=c, high=c, low=c, close=c, volume=0)
        for d, c in closes.items()
    )
    db.add_all(
        TickerSplit(ticker=symbol, date=d, ratio=r) for d, r in (splits or {}).items()
    )
    db.commit()


def _portfolio(client: TestClient) -> int:
    response = client.post("/api/portfolios", json={"name": "US", "currency": "USD"})
    assert response.status_code == 201, response.text
    return response.json()["portfolio"]["id"]


def _record(client: TestClient, pid: int, **fields) -> dict:
    response = client.post(
        f"/api/portfolios/{pid}/transactions", json={"fees": 0, **fields}
    )
    assert response.status_code == 201, response.text
    return response.json()["transaction"]


def _summary(client: TestClient, pid: int) -> dict:
    response = client.get(f"/api/portfolios/{pid}/summary")
    assert response.status_code == 200, response.text
    return response.json()


def _gains_add_up(summary: dict) -> None:
    """Every Closed Lot's gain is proceeds − cost, and they sum to the KPI."""
    for closed in summary["closed_lots"]:
        assert closed["realized_gain"] == pytest.approx(closed["proceeds"] - closed["cost"])
    total = sum(c["realized_gain"] for c in summary["closed_lots"])
    assert total == pytest.approx(summary["realized_gain"])


@pytest.fixture
def spy_two_lots(client: TestClient, db_session: Session) -> int:
    """Two SPY Lots: 10 @ 100 (+10 fees) on 01-02, 10 @ 120 on 01-03."""
    _seed_ticker(db_session, "SPY", {date(2024, 1, 2): 100.0, date(2024, 1, 5): 150.0})
    pid = _portfolio(client)
    _record(client, pid, kind="buy", date="2024-01-02", ticker="SPY", units=10, price=100, fees=10)
    _record(client, pid, kind="buy", date="2024-01-03", ticker="SPY", units=10, price=120)
    return pid


class TestClosedLots:
    def test_no_sells_no_closed_lots(self, client: TestClient, spy_two_lots: int) -> None:
        assert _summary(client, spy_two_lots)["closed_lots"] == []

    def test_a_single_lot_sell(self, client: TestClient, spy_two_lots: int) -> None:
        sell = _record(
            client, spy_two_lots, kind="sell", date="2024-01-04", ticker="SPY",
            units=10, price=130, fees=5,
        )

        summary = _summary(client, spy_two_lots)
        (closed,) = summary["closed_lots"]
        assert closed["sell_transaction_id"] == sell["id"]
        assert closed["ticker"] == "SPY"
        assert closed["currency"] == "USD"
        assert closed["buy_date"] == "2024-01-02"
        assert closed["sell_date"] == "2024-01-04"
        assert closed["units"] == pytest.approx(10.0)
        assert closed["buy_price"] == pytest.approx(100.0)
        assert closed["sell_price"] == pytest.approx(130.0)
        assert closed["cost"] == pytest.approx(1010.0)
        # 10 × 130 − 5 fees.
        assert closed["proceeds"] == pytest.approx(1295.0)
        assert closed["realized_gain"] == pytest.approx(285.0)
        assert closed["realized_gain_pct"] == pytest.approx(285.0 / 1010.0)
        assert closed["days_held"] == 2
        assert summary["realized_gain"] == pytest.approx(285.0)

    def test_a_multi_lot_sell_shares_its_proceeds_by_units(
        self, client: TestClient, spy_two_lots: int
    ) -> None:
        # 15 units: all of the first Lot and half of the second.
        sell = _record(
            client, spy_two_lots, kind="sell", date="2024-01-04", ticker="SPY",
            units=15, price=140, fees=7,
        )

        summary = _summary(client, spy_two_lots)
        first, second = summary["closed_lots"]
        assert {first["sell_transaction_id"], second["sell_transaction_id"]} == {sell["id"]}
        assert (first["buy_date"], second["buy_date"]) == ("2024-01-02", "2024-01-03")
        assert (first["units"], second["units"]) == pytest.approx((10.0, 5.0))
        assert (first["cost"], second["cost"]) == pytest.approx((1010.0, 600.0))
        # Proceeds 15 × 140 − 7 = 2093, shared 10/15 and 5/15.
        assert first["proceeds"] == pytest.approx(2093.0 * 10 / 15)
        assert second["proceeds"] == pytest.approx(2093.0 * 5 / 15)
        assert first["proceeds"] + second["proceeds"] == pytest.approx(2093.0)
        assert first["realized_gain"] + second["realized_gain"] == pytest.approx(483.0)
        assert summary["realized_gain"] == pytest.approx(483.0)
        _gains_add_up(summary)

    def test_a_lot_partly_consumed_by_two_sells_is_two_closed_lots(
        self, client: TestClient, spy_two_lots: int
    ) -> None:
        first_sell = _record(
            client, spy_two_lots, kind="sell", date="2024-01-04", ticker="SPY",
            units=5, price=110,
        )
        second_sell = _record(
            client, spy_two_lots, kind="sell", date="2024-01-05", ticker="SPY",
            units=10, price=130,
        )

        summary = _summary(client, spy_two_lots)
        closed = summary["closed_lots"]
        assert [(c["sell_transaction_id"], c["buy_date"], c["units"]) for c in closed] == [
            (first_sell["id"], "2024-01-02", 5.0),
            (second_sell["id"], "2024-01-02", 5.0),
            (second_sell["id"], "2024-01-03", 5.0),
        ]
        # The first Lot's cost 1010 is split evenly between its two Closed Lots.
        assert [c["cost"] for c in closed] == pytest.approx([505.0, 505.0, 600.0])
        assert [c["realized_gain"] for c in closed] == pytest.approx([45.0, 145.0, 50.0])
        assert summary["realized_gain"] == pytest.approx(240.0)
        _gains_add_up(summary)

    def test_a_fully_sold_instrument_keeps_its_closed_lots(
        self, client: TestClient, spy_two_lots: int
    ) -> None:
        _record(
            client, spy_two_lots, kind="sell", date="2024-01-04", ticker="SPY",
            units=20, price=100, fees=5,
        )

        summary = _summary(client, spy_two_lots)
        assert summary["holdings"] == []
        assert [c["ticker"] for c in summary["closed_lots"]] == ["SPY", "SPY"]
        assert summary["realized_gain"] == pytest.approx(-215.0)
        _gains_add_up(summary)

    def test_closed_lots_follow_the_replay_across_instruments(
        self, client: TestClient, db_session: Session, spy_two_lots: int
    ) -> None:
        _seed_ticker(db_session, "QQQ", {date(2024, 1, 2): 400.0})
        _record(client, spy_two_lots, kind="buy", date="2024-01-02", ticker="QQQ", units=2, price=400)
        _record(client, spy_two_lots, kind="sell", date="2024-01-05", ticker="SPY", units=3, price=90)
        _record(client, spy_two_lots, kind="sell", date="2024-01-04", ticker="QQQ", units=1, price=410)

        summary = _summary(client, spy_two_lots)
        # Sell order (by date), not entry order.
        assert [(c["ticker"], c["sell_date"]) for c in summary["closed_lots"]] == [
            ("QQQ", "2024-01-04"),
            ("SPY", "2024-01-05"),
        ]
        _gains_add_up(summary)


class TestClosedLotsAcrossASplit:
    """A 2-for-1 split on 01-04: Closed Lots are in split-adjusted units."""

    @pytest.fixture
    def nvda(self, client: TestClient, db_session: Session) -> int:
        _seed_ticker(
            db_session,
            "NVDA",
            {date(2024, 1, 2): 60.0, date(2024, 1, 5): 60.0},
            {date(2024, 1, 4): 2.0},
        )
        pid = _portfolio(client)
        _record(client, pid, kind="buy", date="2024-01-02", ticker="NVDA", units=10, price=120)
        return pid

    def test_a_post_split_sell(self, client: TestClient, nvda: int) -> None:
        _record(client, nvda, kind="sell", date="2024-01-05", ticker="NVDA", units=15, price=66)

        summary = _summary(client, nvda)
        (closed,) = summary["closed_lots"]
        # 15 of the Lot's 20 split-adjusted units, at its split-adjusted price.
        assert closed["units"] == pytest.approx(15.0)
        assert closed["buy_price"] == pytest.approx(60.0)
        assert closed["sell_price"] == pytest.approx(66.0)
        assert closed["cost"] == pytest.approx(900.0)
        assert closed["proceeds"] == pytest.approx(990.0)
        assert closed["realized_gain"] == pytest.approx(90.0)
        assert summary["realized_gain"] == pytest.approx(90.0)

    def test_a_pre_split_sell_is_in_the_same_split_adjusted_units(
        self, client: TestClient, nvda: int
    ) -> None:
        _record(client, nvda, kind="sell", date="2024-01-03", ticker="NVDA", units=4, price=130)

        (closed,) = _summary(client, nvda)["closed_lots"]
        # 4 units entered before the split are 8 split-adjusted ones.
        assert closed["units"] == pytest.approx(8.0)
        assert closed["buy_price"] == pytest.approx(60.0)
        assert closed["sell_price"] == pytest.approx(65.0)
        assert closed["cost"] == pytest.approx(480.0)
        assert closed["proceeds"] == pytest.approx(520.0)
        assert closed["realized_gain"] == pytest.approx(40.0)
