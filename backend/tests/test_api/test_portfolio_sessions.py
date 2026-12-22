"""Portfolio API: the session of a Buy or Sell (#134).

A Transaction's session is the last stored bar on or before its date (a
weekend's is the Friday before), with its prices in the basis of that date:
stored bars are split-adjusted, so a split after the date is multiplied back,
like the price a broker reported that day. The backend serves it as a fact;
the frontend decides whether the entered price looks right.

Tests stay at the HTTP seam: seed tickers, bars and split events directly.
"""

from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from asistrader.market_data.bars import BarsUnavailableError
from asistrader.market_data.fx.fake import FakeFx
from asistrader.models.db import MarketData, Ticker, TickerSplit

pytestmark = pytest.mark.usefixtures("signed_in")

FRIDAY = date(2026, 1, 30)
SATURDAY = date(2026, 1, 31)


def _seed(
    db: Session,
    symbol: str,
    bars: dict[date, tuple[float, float, float]],
    splits: dict[date, float] | None = None,
    currency: str = "USD",
) -> None:
    """`bars` maps a day to its (low, high, close), split-adjusted as stored."""
    db.add(Ticker(symbol=symbol, currency=currency, price_hint=2))
    db.add_all(
        MarketData(ticker=symbol, date=d, open=c, high=h, low=lo, close=c, volume=0)
        for d, (lo, h, c) in bars.items()
    )
    db.add_all(TickerSplit(ticker=symbol, date=d, ratio=r) for d, r in (splits or {}).items())
    db.commit()


def _portfolio(client: TestClient, currency: str = "USD") -> int:
    response = client.post("/api/portfolios", json={"name": "Broker", "currency": currency})
    assert response.status_code == 201, response.text
    return response.json()["portfolio"]["id"]


def _session(client: TestClient, pid: int, ticker: str, on: date) -> dict:
    response = client.get(
        f"/api/portfolios/{pid}/session", params={"ticker": ticker, "on": on.isoformat()}
    )
    assert response.status_code == 200, response.text
    return response.json()


def _record(client: TestClient, pid: int, **fields) -> None:
    response = client.post(f"/api/portfolios/{pid}/transactions", json={"fees": 0, **fields})
    assert response.status_code == 201, response.text


def _transactions(client: TestClient, pid: int) -> list[dict]:
    response = client.get(f"/api/portfolios/{pid}/transactions")
    assert response.status_code == 200, response.text
    return response.json()["transactions"]


def test_the_session_of_a_trading_day_is_its_bar(client: TestClient, db_session: Session) -> None:
    _seed(db_session, "AMD", {date(2026, 1, 29): (240.91, 260.53, 252.18), FRIDAY: (234.55, 245.24, 236.73)})
    pid = _portfolio(client)

    body = _session(client, pid, "AMD", FRIDAY)

    assert body["session"] == {"date": "2026-01-30", "close": 236.73, "low": 234.55, "high": 245.24}


def test_a_weekend_has_the_session_before_it(client: TestClient, db_session: Session) -> None:
    _seed(db_session, "AMD", {FRIDAY: (234.55, 245.24, 236.73), date(2026, 2, 2): (235.0, 249.97, 246.27)})
    pid = _portfolio(client)

    assert _session(client, pid, "amd", SATURDAY)["session"]["date"] == "2026-01-30"


def test_a_later_split_is_multiplied_back_into_the_prices_of_that_day(
    client: TestClient, db_session: Session
) -> None:
    # SNDK split 8-for-1 on 2026-11-20: its stored 2026-01-30 bar is an
    # eighth of what it traded at that day.
    _seed(
        db_session,
        "SNDK",
        {FRIDAY: (66.62, 84.59, 72.03), date(2026, 12, 1): (90.0, 95.0, 92.0)},
        splits={date(2026, 11, 20): 8.0},
    )
    pid = _portfolio(client)

    before = _session(client, pid, "SNDK", SATURDAY)["session"]
    after = _session(client, pid, "SNDK", date(2026, 12, 1))["session"]

    assert before == {
        "date": "2026-01-30",
        "close": pytest.approx(576.24),
        "low": pytest.approx(532.96),
        "high": pytest.approx(676.72),
    }
    assert after["close"] == 92.0


def test_no_session_without_a_bar_on_or_before_the_date(client: TestClient, db_session: Session) -> None:
    _seed(db_session, "AMD", {date(2026, 2, 2): (235.0, 249.97, 246.27)})
    pid = _portfolio(client)

    assert _session(client, pid, "AMD", SATURDAY)["session"] is None
    assert _session(client, pid, "NOPE", SATURDAY)["session"] is None


def test_the_session_comes_with_the_stored_fx_rate_into_the_portfolio_currency(
    client: TestClient, db_session: Session, fake_fx: FakeFx
) -> None:
    _seed(db_session, "AMD", {FRIDAY: (234.55, 245.24, 236.73)})
    fake_fx.set_rate("EUR", FRIDAY, 1.20)
    pid = _portfolio(client, currency="EUR")

    body = _session(client, pid, "AMD", SATURDAY)

    # 1 USD = 1/1.20 EUR, from Friday's rate (the last one on or before Saturday).
    assert body["fx_rate"] == pytest.approx(1 / 1.20)


def test_no_fx_rate_when_none_is_stored(
    client: TestClient, db_session: Session, fake_fx: FakeFx
) -> None:
    _seed(db_session, "AMD", {FRIDAY: (234.55, 245.24, 236.73)})
    pid = _portfolio(client, currency="EUR")

    body = _session(client, pid, "AMD", SATURDAY)

    assert body["fx_rate"] is None
    assert body["session"]["close"] == 236.73


def test_same_currency_has_a_rate_of_one(client: TestClient, db_session: Session) -> None:
    _seed(db_session, "AMD", {FRIDAY: (234.55, 245.24, 236.73)})
    pid = _portfolio(client)

    assert _session(client, pid, "AMD", FRIDAY)["fx_rate"] == 1.0


def test_another_users_portfolio_is_not_found(client: TestClient, db_session: Session) -> None:
    response = client.get("/api/portfolios/999/session", params={"ticker": "AMD", "on": "2026-01-30"})

    assert response.status_code == 404


def test_each_buy_and_sell_in_the_list_carries_its_session(
    client: TestClient, db_session: Session
) -> None:
    _seed(
        db_session,
        "AMD",
        {FRIDAY: (234.55, 245.24, 236.73), date(2026, 5, 28): (500.0, 520.0, 518.09)},
    )
    pid = _portfolio(client)
    _record(client, pid, kind="deposit", date="2026-01-30", amount=5000)
    _record(client, pid, kind="buy", date="2026-01-31", ticker="AMD", units=4, price=515)
    _record(client, pid, kind="sell", date="2026-05-28", ticker="AMD", units=1, price=518)

    deposit, buy, sell = _transactions(client, pid)

    assert deposit["session"] is None
    assert buy["session"] == {"date": "2026-01-30", "close": 236.73, "low": 234.55, "high": 245.24}
    assert sell["session"]["date"] == "2026-05-28"


def test_the_list_still_loads_when_bars_are_unavailable(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed(db_session, "AMD", {FRIDAY: (234.55, 245.24, 236.73)})
    pid = _portfolio(client)
    _record(client, pid, kind="buy", date="2026-01-30", ticker="AMD", units=1, price=236)

    class _Down:
        def get_bars_before(self, symbols, day):
            raise BarsUnavailableError("market data is down")

    from asistrader.services import transaction_sessions

    monkeypatch.setattr(transaction_sessions.market_data, "bars", lambda db: _Down())

    [buy] = _transactions(client, pid)

    assert buy["session"] is None
