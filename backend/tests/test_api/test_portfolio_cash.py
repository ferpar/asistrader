"""Portfolio Cash, Implicit Funding and Total Value (ADR 0007).

Cash is derived by the replay: a Sell's net proceeds go into it and a Buy
draws it down; a Buy that needs more than the Cash available gets Implicit
Funding for the shortfall on its date. Total Value is Portfolio Value plus
Cash. Tests stay at the HTTP seam: seed tickers, closes and FX rates
directly, record Transactions through the API and assert on what it returns.
"""

from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from asistrader.models.db import MarketData, Ticker

pytestmark = pytest.mark.usefixtures("signed_in")


def _seed_ticker(db: Session, symbol: str, closes: dict[date, float]) -> None:
    db.add(Ticker(symbol=symbol, currency="USD", price_hint=2))
    db.add_all(
        MarketData(ticker=symbol, date=d, open=c, high=c, low=c, close=c, volume=0)
        for d, c in closes.items()
    )
    db.commit()


def _portfolio(client: TestClient, currency: str = "USD") -> int:
    response = client.post("/api/portfolios", json={"name": "P", "currency": currency})
    assert response.status_code == 201, response.text
    return response.json()["portfolio"]["id"]


def _record(client: TestClient, pid: int, kind: str, day: str, **fields) -> dict:
    body = {"kind": kind, "date": day, "ticker": "SPY", "fees": 0, **fields}
    response = client.post(f"/api/portfolios/{pid}/transactions", json=body)
    assert response.status_code == 201, response.text
    return response.json()["transaction"]


def _summary(client: TestClient, pid: int) -> dict:
    response = client.get(f"/api/portfolios/{pid}/summary")
    assert response.status_code == 200, response.text
    return response.json()


def _history(client: TestClient, pid: int, to: str) -> dict:
    response = client.get(f"/api/portfolios/{pid}/history", params={"to": to})
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture
def spy(db_session: Session) -> None:
    """SPY at 100 from 2024-01-02, 120 from 2024-01-04."""
    _seed_ticker(db_session, "SPY", {date(2024, 1, 2): 100.0, date(2024, 1, 4): 120.0})


@pytest.mark.usefixtures("spy")
class TestSummary:
    def test_an_empty_portfolio_has_no_cash(self, client: TestClient) -> None:
        summary = _summary(client, _portfolio(client))

        assert summary["cash"] == 0
        assert summary["implicit_funding"] == 0
        assert summary["total_value"] == 0

    def test_buys_alone_are_implicitly_funded_and_leave_no_cash(
        self, client: TestClient
    ) -> None:
        pid = _portfolio(client)
        _record(client, pid, "buy", "2024-01-02", units=10, price=100.0, fees=1.0)
        _record(client, pid, "buy", "2024-01-03", units=5, price=100.0)

        summary = _summary(client, pid)

        assert summary["cash"] == pytest.approx(0.0)
        # Each Buy's full cost, fees included.
        assert summary["implicit_funding"] == pytest.approx(1501.0)
        # 15 units at 120.
        assert summary["portfolio_value"] == pytest.approx(1800.0)
        assert summary["total_value"] == pytest.approx(1800.0)

    def test_cash_after_a_sell_is_its_net_proceeds(self, client: TestClient) -> None:
        pid = _portfolio(client)
        _record(client, pid, "buy", "2024-01-02", units=10, price=100.0)
        _record(client, pid, "sell", "2024-01-04", units=4, price=110.0, fees=1.0)

        summary = _summary(client, pid)

        assert summary["cash"] == pytest.approx(439.0)
        assert summary["implicit_funding"] == pytest.approx(1000.0)
        # 6 units at 120, plus the Cash.
        assert summary["portfolio_value"] == pytest.approx(720.0)
        assert summary["total_value"] == pytest.approx(1159.0)

    def test_a_later_buy_draws_cash_down_before_any_implicit_funding(
        self, client: TestClient
    ) -> None:
        pid = _portfolio(client)
        _record(client, pid, "buy", "2024-01-02", units=10, price=100.0)
        _record(client, pid, "sell", "2024-01-03", units=10, price=120.0)
        # 500 of the 1200 Cash: no shortfall.
        _record(client, pid, "buy", "2024-01-04", units=5, price=100.0)

        summary = _summary(client, pid)
        assert summary["cash"] == pytest.approx(700.0)
        assert summary["implicit_funding"] == pytest.approx(1000.0)

        # 1000 against the 700 left: 300 short, so Cash ends at 0.
        _record(client, pid, "buy", "2024-01-05", units=10, price=100.0)

        summary = _summary(client, pid)
        assert summary["cash"] == pytest.approx(0.0)
        assert summary["implicit_funding"] == pytest.approx(1300.0)
        assert summary["total_value"] == pytest.approx(summary["portfolio_value"])

    def test_editing_a_buy_reshapes_implicit_funding(self, client: TestClient) -> None:
        pid = _portfolio(client)
        _record(client, pid, "buy", "2024-01-02", units=10, price=100.0)
        _record(client, pid, "sell", "2024-01-03", units=10, price=120.0)
        later = _record(client, pid, "buy", "2024-01-04", units=15, price=100.0)
        # 1500 against 1200 of Cash: 300 short.
        assert _summary(client, pid)["implicit_funding"] == pytest.approx(1300.0)

        response = client.put(
            f"/api/portfolios/{pid}/transactions/{later['id']}",
            json={"kind": "buy", "date": "2024-01-04", "ticker": "SPY", "units": 10,
                  "price": 100.0, "fees": 0},
        )
        assert response.status_code == 200, response.text

        summary = _summary(client, pid)
        # Now covered by the Cash: no shortfall, 200 left over.
        assert summary["implicit_funding"] == pytest.approx(1000.0)
        assert summary["cash"] == pytest.approx(200.0)

    def test_deleting_a_buy_removes_its_implicit_funding(self, client: TestClient) -> None:
        pid = _portfolio(client)
        _record(client, pid, "buy", "2024-01-02", units=10, price=100.0)
        second = _record(client, pid, "buy", "2024-01-03", units=5, price=100.0)

        response = client.delete(f"/api/portfolios/{pid}/transactions/{second['id']}")
        assert response.status_code in (200, 204), response.text

        assert _summary(client, pid)["implicit_funding"] == pytest.approx(1000.0)

    def test_cash_is_in_portfolio_currency(
        self, client: TestClient, db_session: Session
    ) -> None:
        pid = _portfolio(client, currency="EUR")
        _record(client, pid, "buy", "2024-01-02", units=10, price=100.0, fx_rate=0.9)
        _record(client, pid, "sell", "2024-01-04", units=10, price=110.0, fx_rate=0.8)

        summary = _summary(client, pid)

        # 1100 USD at 0.8.
        assert summary["cash"] == pytest.approx(880.0)
        # 1000 USD at 0.9.
        assert summary["implicit_funding"] == pytest.approx(900.0)
        assert summary["total_value"] == pytest.approx(880.0)


@pytest.mark.usefixtures("spy")
class TestHistory:
    def test_cash_and_total_value_per_day(self, client: TestClient) -> None:
        pid = _portfolio(client)
        _record(client, pid, "buy", "2024-01-02", units=10, price=100.0)
        _record(client, pid, "sell", "2024-01-04", units=4, price=120.0)
        # 300 of the 480 Cash.
        _record(client, pid, "buy", "2024-01-08", units=2, price=150.0)

        history = _history(client, pid, to="2024-01-08")

        assert history["dates"] == ["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05",
                                    "2024-01-08"]
        assert history["cash"] == pytest.approx([0.0, 0.0, 480.0, 480.0, 180.0])
        assert history["portfolio_value"] == pytest.approx([1000.0, 1000.0, 720.0, 720.0, 960.0])
        assert history["total_value"] == pytest.approx([1000.0, 1000.0, 1200.0, 1200.0, 1140.0])

    def test_the_summary_matches_the_last_history_row(self, client: TestClient) -> None:
        pid = _portfolio(client)
        _record(client, pid, "buy", "2024-01-02", units=10, price=100.0)
        _record(client, pid, "sell", "2024-01-04", units=4, price=120.0)

        history = client.get(f"/api/portfolios/{pid}/history").json()
        summary = _summary(client, pid)

        assert history["cash"][-1] == pytest.approx(summary["cash"])
        assert history["total_value"][-1] == pytest.approx(summary["total_value"])
