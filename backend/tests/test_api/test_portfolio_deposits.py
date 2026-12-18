"""Deposits and Withdrawals: real money moving into and out of a Portfolio's Cash.

A Deposit adds to Cash, so a later Buy uses it before any Implicit Funding.
A Withdrawal beyond the Cash available on its date is rejected, like an
oversell, on create, on edit, and when an edit of an earlier Transaction
would leave it uncovered. Cash is settled per day: a day's Sell proceeds and
Deposits are available to every Buy and Withdrawal of that day, whatever
order they were entered in. Neither kind is a Holdings flow, so the Gains,
XIRR and the Performance Index ignore them (see also
test_portfolio_figures_regression.py).
"""

from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from asistrader.models.db import MarketData, Ticker

pytestmark = pytest.mark.usefixtures("signed_in")


def _portfolio(client: TestClient, currency: str = "USD") -> int:
    response = client.post("/api/portfolios", json={"name": "P", "currency": currency})
    assert response.status_code == 201, response.text
    return response.json()["portfolio"]["id"]


def _post(client: TestClient, pid: int, body: dict):
    return client.post(f"/api/portfolios/{pid}/transactions", json=body)


def _money(client: TestClient, pid: int, kind: str, day: str, amount: float, **extra) -> dict:
    response = _post(client, pid, {"kind": kind, "date": day, "amount": amount, **extra})
    assert response.status_code == 201, response.text
    return response.json()["transaction"]


def _trade(client: TestClient, pid: int, kind: str, day: str, units: float, price: float,
           fees: float = 0) -> dict:
    body = {"kind": kind, "date": day, "ticker": "SPY", "units": units, "price": price,
            "fees": fees}
    response = _post(client, pid, body)
    assert response.status_code == 201, response.text
    return response.json()["transaction"]


def _put(client: TestClient, pid: int, tx_id: int, body: dict):
    return client.put(f"/api/portfolios/{pid}/transactions/{tx_id}", json=body)


def _summary(client: TestClient, pid: int) -> dict:
    response = client.get(f"/api/portfolios/{pid}/summary")
    assert response.status_code == 200, response.text
    return response.json()


def _transactions(client: TestClient, pid: int) -> list[dict]:
    return client.get(f"/api/portfolios/{pid}/transactions").json()["transactions"]


@pytest.fixture(autouse=True)
def spy(db_session: Session) -> None:
    """SPY at 100 from 2024-01-02, 120 from 2024-01-04."""
    db_session.add(Ticker(symbol="SPY", currency="USD", price_hint=2))
    db_session.add_all(
        MarketData(ticker="SPY", date=d, open=c, high=c, low=c, close=c, volume=0)
        for d, c in {date(2024, 1, 2): 100.0, date(2024, 1, 4): 120.0}.items()
    )
    db_session.commit()


class TestRecording:
    def test_a_deposit_is_a_dated_amount_with_an_optional_note(
        self, client: TestClient
    ) -> None:
        pid = _portfolio(client)

        tx = _money(client, pid, "deposit", "2024-01-02", 1000, note="Salary")

        assert tx["kind"] == "deposit"
        assert tx["amount"] == 1000
        assert tx["note"] == "Salary"
        assert tx["ticker"] is None
        assert tx["units"] is None
        assert tx["price"] is None
        assert [t["kind"] for t in _transactions(client, pid)] == ["deposit"]

    @pytest.mark.parametrize(
        "body",
        [
            {"kind": "deposit", "date": "2024-01-02"},
            {"kind": "deposit", "date": "2024-01-02", "amount": 0},
            {"kind": "withdrawal", "date": "2024-01-02", "amount": -5},
            {"kind": "deposit", "date": "2999-01-02", "amount": 10},
            {"kind": "deposit", "date": "2024-01-02", "amount": 10, "ticker": "SPY"},
            {"kind": "deposit", "date": "2024-01-02", "amount": 10, "units": 1},
            {"kind": "deposit", "date": "2024-01-02", "amount": 10, "fx_rate": 1.1},
            {"kind": "deposit", "date": "2024-01-02", "amount": 10, "fees": 1},
            {"kind": "buy", "date": "2024-01-02", "units": 1, "price": 100},
            {"kind": "buy", "date": "2024-01-02", "ticker": "SPY", "price": 100},
            {"kind": "buy", "date": "2024-01-02", "ticker": "SPY", "units": 1, "price": 100,
             "amount": 100},
        ],
    )
    def test_invalid_money_movements_are_rejected(self, client: TestClient, body: dict) -> None:
        pid = _portfolio(client)

        assert _post(client, pid, body).status_code == 422
        assert _transactions(client, pid) == []

    def test_a_deposit_can_be_edited_into_a_withdrawal_and_deleted(
        self, client: TestClient
    ) -> None:
        pid = _portfolio(client)
        _money(client, pid, "deposit", "2024-01-02", 1000)
        tx = _money(client, pid, "deposit", "2024-01-03", 300)

        response = _put(client, pid, tx["id"], {"kind": "withdrawal", "date": "2024-01-03",
                                                "amount": 200, "note": "Rent"})

        assert response.status_code == 200, response.text
        assert response.json()["transaction"]["note"] == "Rent"
        assert _summary(client, pid)["cash"] == pytest.approx(800.0)

        assert client.delete(f"/api/portfolios/{pid}/transactions/{tx['id']}").status_code == 204
        assert _summary(client, pid)["cash"] == pytest.approx(1000.0)


class TestFunding:
    def test_a_deposit_before_a_buy_funds_it(self, client: TestClient) -> None:
        pid = _portfolio(client)
        _money(client, pid, "deposit", "2024-01-02", 2000)
        _trade(client, pid, "buy", "2024-01-03", 10, 100)

        summary = _summary(client, pid)

        assert summary["implicit_funding"] == pytest.approx(0.0)
        assert summary["cash"] == pytest.approx(1000.0)
        assert summary["deposits"] == pytest.approx(2000.0)
        # 10 × 120 + 1000.
        assert summary["total_value"] == pytest.approx(2200.0)

    def test_a_partly_funded_buy_gets_implicit_funding_for_the_rest(
        self, client: TestClient
    ) -> None:
        pid = _portfolio(client)
        _money(client, pid, "deposit", "2024-01-02", 600)
        _trade(client, pid, "buy", "2024-01-03", 10, 100)

        summary = _summary(client, pid)

        assert summary["implicit_funding"] == pytest.approx(400.0)
        assert summary["cash"] == pytest.approx(0.0)

    def test_a_deposit_after_the_buy_does_not_fund_it(self, client: TestClient) -> None:
        pid = _portfolio(client)
        _trade(client, pid, "buy", "2024-01-02", 10, 100)
        _money(client, pid, "deposit", "2024-01-03", 600)

        summary = _summary(client, pid)

        assert summary["implicit_funding"] == pytest.approx(1000.0)
        assert summary["cash"] == pytest.approx(600.0)

    def test_a_days_sell_proceeds_fund_that_days_buys_in_any_entry_order(
        self, client: TestClient
    ) -> None:
        pid = _portfolio(client)
        _trade(client, pid, "buy", "2024-01-02", 10, 100)
        # Entered before the Sell that pays for it, on the same day.
        _trade(client, pid, "buy", "2024-01-04", 5, 120)
        _trade(client, pid, "sell", "2024-01-04", 10, 120)

        summary = _summary(client, pid)

        # Only the first Buy needed funding; 1200 − 600 is left.
        assert summary["implicit_funding"] == pytest.approx(1000.0)
        assert summary["cash"] == pytest.approx(600.0)

    def test_a_sell_whose_fees_exceed_its_proceeds_never_makes_cash_negative(
        self, client: TestClient
    ) -> None:
        pid = _portfolio(client)
        _trade(client, pid, "buy", "2024-01-02", 1, 1)
        # Net proceeds 1 − 5 = −4: money the Sell needs, funded like a Buy's.
        _trade(client, pid, "sell", "2024-01-03", 1, 1, fees=5)

        summary = _summary(client, pid)

        assert summary["cash"] == pytest.approx(0.0)
        assert summary["implicit_funding"] == pytest.approx(5.0)
        assert summary["realized_gain"] == pytest.approx(-5.0)


class TestWithdrawals:
    def test_a_withdrawal_within_cash_reduces_it(self, client: TestClient) -> None:
        pid = _portfolio(client)
        _money(client, pid, "deposit", "2024-01-02", 1000)
        _money(client, pid, "withdrawal", "2024-01-03", 400)

        summary = _summary(client, pid)

        assert summary["cash"] == pytest.approx(600.0)
        assert summary["withdrawals"] == pytest.approx(400.0)
        assert summary["total_value"] == pytest.approx(600.0)

    def test_a_withdrawal_of_that_days_sell_proceeds_is_covered(
        self, client: TestClient
    ) -> None:
        pid = _portfolio(client)
        # Listed before the Sell that pays for it, on the same day.
        csv = (
            "date,kind,ticker,units,price,fees,amount\n"
            "2024-01-02,buy,SPY,10,100,0,\n"
            "2024-01-04,withdrawal,,,,,1200\n"
            "2024-01-04,sell,SPY,10,120,0,\n"
        )

        response = client.post(f"/api/portfolios/{pid}/transactions/import", json={"csv": csv})

        assert response.json()["created"] == 3, response.text
        assert _summary(client, pid)["cash"] == pytest.approx(0.0)

    def test_a_withdrawal_beyond_cash_is_rejected_naming_the_shortfall(
        self, client: TestClient
    ) -> None:
        pid = _portfolio(client)
        _money(client, pid, "deposit", "2024-01-02", 1000)

        response = _post(client, pid, {"kind": "withdrawal", "date": "2024-01-03",
                                       "amount": 1250})

        assert response.status_code == 422
        assert "250" in response.json()["detail"]
        assert len(_transactions(client, pid)) == 1

    def test_a_withdrawal_is_not_implicitly_funded(self, client: TestClient) -> None:
        pid = _portfolio(client)
        _trade(client, pid, "buy", "2024-01-02", 10, 100)

        response = _post(client, pid, {"kind": "withdrawal", "date": "2024-01-03",
                                       "amount": 1})

        assert response.status_code == 422

    def test_editing_a_withdrawal_beyond_cash_is_rejected(self, client: TestClient) -> None:
        pid = _portfolio(client)
        _money(client, pid, "deposit", "2024-01-02", 1000)
        tx = _money(client, pid, "withdrawal", "2024-01-03", 500)

        response = _put(client, pid, tx["id"], {"kind": "withdrawal", "date": "2024-01-03",
                                                "amount": 1500})

        assert response.status_code == 422
        assert _summary(client, pid)["cash"] == pytest.approx(500.0)

    def test_shrinking_an_earlier_deposit_below_a_later_withdrawal_is_rejected(
        self, client: TestClient
    ) -> None:
        pid = _portfolio(client)
        deposit = _money(client, pid, "deposit", "2024-01-02", 1000)
        _money(client, pid, "withdrawal", "2024-01-03", 800)

        response = _put(client, pid, deposit["id"], {"kind": "deposit", "date": "2024-01-02",
                                                     "amount": 500})

        assert response.status_code == 422
        assert "300" in response.json()["detail"]
        assert _summary(client, pid)["cash"] == pytest.approx(200.0)

    def test_an_earlier_buy_that_uncovers_a_withdrawal_is_rejected(
        self, client: TestClient
    ) -> None:
        pid = _portfolio(client)
        _money(client, pid, "deposit", "2024-01-02", 1000)
        _money(client, pid, "withdrawal", "2024-01-05", 800)

        response = _post(client, pid, {"kind": "buy", "date": "2024-01-03", "ticker": "SPY",
                                       "units": 5, "price": 100, "fees": 0})

        assert response.status_code == 422
        assert len(_transactions(client, pid)) == 2

    def test_deleting_the_deposit_a_withdrawal_needs_is_rejected(
        self, client: TestClient
    ) -> None:
        pid = _portfolio(client)
        deposit = _money(client, pid, "deposit", "2024-01-02", 1000)
        _money(client, pid, "withdrawal", "2024-01-03", 800)

        response = client.delete(f"/api/portfolios/{pid}/transactions/{deposit['id']}")

        assert response.status_code == 422
        assert len(_transactions(client, pid)) == 2


class TestMeasurement:
    def test_gains_xirr_and_index_ignore_deposits_and_withdrawals(
        self, client: TestClient
    ) -> None:
        plain = _portfolio(client)
        _trade(client, plain, "buy", "2024-01-02", 10, 100)
        _trade(client, plain, "sell", "2024-01-04", 4, 120)

        funded = client.post("/api/portfolios", json={"name": "F", "currency": "USD"})
        fid = funded.json()["portfolio"]["id"]
        _money(client, fid, "deposit", "2024-01-02", 5000)
        _trade(client, fid, "buy", "2024-01-02", 10, 100)
        _money(client, fid, "withdrawal", "2024-01-03", 1000)
        _trade(client, fid, "sell", "2024-01-04", 4, 120)
        _money(client, fid, "deposit", "2024-01-05", 250)

        a, b = _summary(client, plain), _summary(client, fid)
        for key in ("invested", "portfolio_value", "unrealized_gain", "realized_gain",
                    "total_gain", "xirr"):
            assert b[key] == pytest.approx(a[key]), key
        # 5000 − 1000 − 1000 + 480 + 250.
        assert b["cash"] == pytest.approx(3730.0)
        assert b["implicit_funding"] == pytest.approx(0.0)

        params = {"to": "2024-01-08"}
        ha = client.get(f"/api/portfolios/{plain}/history", params=params).json()
        hb = client.get(f"/api/portfolios/{fid}/history", params=params).json()
        assert hb["performance_index"] == pytest.approx(ha["performance_index"])
        assert hb["total_gain"] == pytest.approx(ha["total_gain"])

    def test_history_shows_implicit_funding_apart_from_cash(self, client: TestClient) -> None:
        pid = _portfolio(client)
        _money(client, pid, "deposit", "2024-01-02", 600)
        _trade(client, pid, "buy", "2024-01-03", 10, 100)

        history = client.get(f"/api/portfolios/{pid}/history",
                             params={"to": "2024-01-04"}).json()

        assert history["dates"] == ["2024-01-02", "2024-01-03", "2024-01-04"]
        assert history["cash"] == pytest.approx([600.0, 0.0, 0.0])
        assert history["implicit_funding"] == pytest.approx([0.0, 400.0, 400.0])
        assert history["total_value"] == pytest.approx([600.0, 1000.0, 1200.0])
