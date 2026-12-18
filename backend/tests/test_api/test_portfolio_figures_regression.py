"""Regression: Cash (ADR 0007) leaves the existing figures as they were.

Two fixture Portfolios exercise everything the replay does (Buys and Sells
with fees, a Sell that partly consumes a Lot, entered and stored FX rates, a
split, a Holding sold out and bought again). Their figures were captured
before Cash existed and are pinned here: Portfolio Value, Invested, the
Gains, XIRR and the Performance Index must not move, neither with Cash nor
when Deposits and Withdrawals are added to the same Buys and Sells.
"""

from collections.abc import Callable
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from asistrader.models.db import FxRate, MarketData, Ticker, TickerSplit

pytestmark = pytest.mark.usefixtures("signed_in")


def _seed_ticker(
    db: Session,
    symbol: str,
    currency: str,
    closes: dict[date, float],
    splits: dict[date, float] | None = None,
) -> None:
    db.add(Ticker(symbol=symbol, currency=currency, price_hint=2))
    db.add_all(
        MarketData(ticker=symbol, date=d, open=c, high=c, low=c, close=c, volume=0)
        for d, c in closes.items()
    )
    db.add_all(TickerSplit(ticker=symbol, date=d, ratio=r) for d, r in (splits or {}).items())
    db.commit()


def _portfolio(client: TestClient) -> int:
    response = client.post("/api/portfolios", json={"name": "Mixed", "currency": "EUR"})
    assert response.status_code == 201, response.text
    return response.json()["portfolio"]["id"]


def _record(client: TestClient, pid: int, kind: str, day: date, **fields) -> None:
    body = {"kind": kind, "date": day.isoformat(), "fees": 0, **fields}
    response = client.post(f"/api/portfolios/{pid}/transactions", json=body)
    assert response.status_code == 201, response.text


def _money(client: TestClient, pid: int, kind: str, day: date, amount: float) -> None:
    body = {"kind": kind, "date": day.isoformat(), "amount": amount}
    response = client.post(f"/api/portfolios/{pid}/transactions", json=body)
    assert response.status_code == 201, response.text


def _seed_mixed_portfolio(
    client: TestClient, db: Session, day: Callable[[int], date], money: bool = False
) -> int:
    """A EUR Portfolio holding a USD instrument that splits 2-for-1 and a EUR
    one; `day(n)` is the n-th day of the fixture's calendar. With `money`,
    Deposits and a Withdrawal move Cash around the same Buys and Sells."""
    _seed_ticker(
        db,
        "AAA",
        "USD",
        # Split-adjusted closes: the 2-for-1 split is on day 6.
        {day(0): 50.0, day(1): 52.0, day(2): 51.0, day(3): 55.0, day(6): 56.0,
         day(7): 54.0, day(8): 57.0, day(9): 58.0, day(10): 60.0},
        splits={day(6): 2.0},
    )
    _seed_ticker(
        db,
        "BBB",
        "EUR",
        {day(1): 50.0, day(2): 49.0, day(3): 51.0, day(7): 53.0, day(8): 52.0,
         day(9): 51.0, day(10): 54.0},
    )
    # USD per EUR: 1.10 for days 0-2, 1.08 for days 3-7, 1.12 from day 8.
    db.add_all(
        FxRate(currency="EUR", date=day(n), rate_to_usd=1.10 if n < 3 else 1.08 if n < 8 else 1.12)
        for n in range(11)
    )
    db.commit()
    pid = _portfolio(client)
    _record(client, pid, "buy", day(0), ticker="AAA", units=10, price=100.0, fees=1.0)
    _record(client, pid, "buy", day(1), ticker="BBB", units=5, price=50.0)
    # Partly consumes the first Lot, at an entered FX rate.
    _record(client, pid, "sell", day(3), ticker="AAA", units=4, price=110.0, fees=1.0,
            fx_rate=0.9)
    # After the split: entered in post-split units.
    _record(client, pid, "buy", day(7), ticker="AAA", units=6, price=55.0)
    # Sells BBB out, then buys it again.
    _record(client, pid, "sell", day(8), ticker="BBB", units=5, price=52.0, fees=0.5)
    _record(client, pid, "buy", day(9), ticker="BBB", units=2, price=51.0)
    if money:
        # Partly funds the first Buy; the Withdrawal takes part of the first
        # Sell's proceeds; the last Deposit stays as Cash.
        _money(client, pid, "deposit", day(0), 300.0)
        _money(client, pid, "withdrawal", day(5), 100.0)
        _money(client, pid, "deposit", day(9), 50.0)
    return pid


class TestHistoryIsUnchanged:
    """Absolute dates, so the business days (and the chained index) are fixed."""

    @pytest.mark.parametrize("money", [False, True], ids=["trades", "with-deposits"])
    def test_money_columns_and_performance_index(
        self, client: TestClient, db_session: Session, money: bool
    ) -> None:
        # Tuesday 2024-01-02 onwards.
        pid = _seed_mixed_portfolio(
            client, db_session, lambda n: date(2024, 1, 2) + timedelta(days=n), money
        )

        response = client.get(f"/api/portfolios/{pid}/history", params={"to": "2024-01-12"})
        assert response.status_code == 200, response.text
        history = response.json()

        assert history["dates"] == GOLDEN_HISTORY["dates"]
        for column in (
            "invested",
            "portfolio_value",
            "unrealized_gain",
            "unrealized_gain_pct",
            "realized_gain",
            "total_gain",
            "weighted_days_open",
            "performance_index",
        ):
            assert history[column] == pytest.approx(GOLDEN_HISTORY[column], rel=1e-9), column


class TestSummaryIsUnchanged:
    """Dates relative to today, so XIRR (which annualises to today) is fixed."""

    @pytest.mark.parametrize("money", [False, True], ids=["trades", "with-deposits"])
    def test_money_figures_and_xirr(
        self, client: TestClient, db_session: Session, money: bool
    ) -> None:
        pid = _seed_mixed_portfolio(
            client, db_session, lambda n: date.today() - timedelta(days=400 - 30 * n), money
        )

        response = client.get(f"/api/portfolios/{pid}/summary")
        assert response.status_code == 200, response.text
        summary = response.json()

        for key, expected in GOLDEN_SUMMARY.items():
            assert summary[key] == pytest.approx(expected, rel=1e-9), key
        holdings = {h["ticker"]: h for h in summary["holdings"]}
        for ticker, expected in GOLDEN_HOLDINGS.items():
            for key, value in expected.items():
                assert holdings[ticker][key] == pytest.approx(value, rel=1e-9), (ticker, key)


# Captured before Cash existed (on master at 2bdaf98).
GOLDEN_HISTORY: dict = {
    "dates": [
        "2024-01-02",
        "2024-01-03",
        "2024-01-04",
        "2024-01-05",
        "2024-01-08",
        "2024-01-09",
        "2024-01-10",
        "2024-01-11",
        "2024-01-12",
    ],
    "invested": [
        909.9999999999999,
        1160.0,
        1160.0,
        795.9999999999999,
        795.9999999999999,
        1101.5555555555554,
        851.5555555555554,
        953.5555555555554,
        953.5555555555554,
    ],
    "portfolio_value": [
        909.090909090909,
        1195.4545454545455,
        1172.2727272727273,
        866.1111111111111,
        877.2222222222222,
        1165.0,
        916.0714285714286,
        1034.142857142857,
        1072.2857142857142,
    ],
    "unrealized_gain": [
        -0.9090909090908781,
        35.454545454545496,
        12.272727272727252,
        70.1111111111112,
        81.22222222222229,
        63.44444444444457,
        64.51587301587313,
        80.58730158730168,
        118.73015873015879,
    ],
    "unrealized_gain_pct": [
        -0.000999000999000965,
        0.030564263322884047,
        0.010579937304075217,
        0.08807928531546634,
        0.10203796761585715,
        0.05759531974984882,
        0.07576237697584266,
        0.08451243466391462,
        0.12451310050937185,
    ],
    "realized_gain": [
        0.0,
        0.0,
        0.0,
        31.100000000000023,
        31.100000000000023,
        31.100000000000023,
        40.60000000000002,
        40.60000000000002,
        40.60000000000002,
    ],
    "total_gain": [
        -0.9090909090908781,
        35.454545454545496,
        12.272727272727252,
        101.21111111111122,
        112.32222222222231,
        94.5444444444446,
        105.11587301587315,
        121.1873015873017,
        159.33015873015881,
    ],
    "weighted_days_open": [
        0.0,
        0.7844827586206895,
        1.7844827586206897,
        2.685929648241206,
        5.685929648241205,
        4.8313496066169055,
        5.4882567849686845,
        5.794220461430902,
        6.7942204614309025,
    ],
    "performance_index": [
        100.0,
        104.0,
        101.98326996197719,
        109.72057118715675,
        111.1281474692242,
        108.87602541791631,
        109.86398689932965,
        111.79142526598456,
        115.91468960443156,
    ],
}

GOLDEN_SUMMARY: dict = {
    "invested": 953.5555555555554,
    "portfolio_value": 1072.2857142857142,
    "unrealized_gain": 118.73015873015879,
    "unrealized_gain_pct": 0.12451310050937185,
    "realized_gain": 40.60000000000002,
    "total_gain": 159.33015873015881,
    "weighted_days_open": 303.82661384292703,
    "simple_tir": 0.149582951641676,
    "xirr": 0.15847447802517817,
}

GOLDEN_HOLDINGS: dict = {
    "AAA": {"units": 18.0, "cost": 851.5555555555554, "value": 964.2857142857142, "unrealized_gain": 112.73015873015879, "xirr": 0.17398568960669247},
    "BBB": {"units": 2.0, "cost": 102.0, "value": 108.0, "unrealized_gain": 6.0, "xirr": 0.08715777829540707},
}
