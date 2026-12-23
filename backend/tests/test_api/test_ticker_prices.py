"""The price a new Trade or Transaction starts from (the stored Quote, else
the Last Close, #142) and the batch prices, which read Quotes through the
port, each with the time it was taken (`as_of`, UTC)."""

from datetime import UTC, date, datetime

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from asistrader.market_data.quotes.fake import FakeQuotes
from asistrader.models.db import MarketData, Ticker


def test_price_of_a_quoted_symbol(
    client: TestClient, auth_headers: dict, fake_quotes: FakeQuotes
) -> None:
    fake_quotes.set_quote("ASML", 850.5, "EUR", as_of=datetime(2026, 12, 14, 9, 50, 3, tzinfo=UTC))

    response = client.get("/api/tickers/asml/price", headers=auth_headers)

    assert response.status_code == 200
    assert response.json() == {
        "symbol": "ASML", "price": 850.5, "currency": "EUR", "valid": True,
        "kind": "quote", "as_of": "2026-12-14T09:50:03Z", "close_date": None,
    }


def test_an_unpriced_symbol_starts_from_its_last_close(
    client: TestClient, auth_headers: dict, db_session: Session
) -> None:
    db_session.add(Ticker(symbol="NEW", name="Just added", currency="USD"))
    db_session.add_all([
        MarketData(ticker="NEW", date=date(2026, 12, 18), open=10, high=11, low=9, close=10.5),
        MarketData(ticker="NEW", date=date(2026, 12, 22), open=11, high=12, low=10, close=11.25),
    ])
    db_session.commit()

    response = client.get("/api/tickers/new/price", headers=auth_headers)

    assert response.status_code == 200
    assert response.json() == {
        "symbol": "NEW", "price": 11.25, "currency": "USD", "valid": True,
        "kind": "last_close", "as_of": None, "close_date": "2026-12-22",
    }


def test_a_symbol_with_a_quote_starts_from_it_not_its_last_close(
    client: TestClient, auth_headers: dict, db_session: Session, fake_quotes: FakeQuotes
) -> None:
    db_session.add(Ticker(symbol="NEW", name="Just added", currency="USD"))
    db_session.add(MarketData(ticker="NEW", date=date(2026, 12, 22), close=11.25))
    db_session.commit()
    fake_quotes.set_quote("NEW", 11.6, "USD", as_of=datetime(2026, 12, 23, 14, 50, tzinfo=UTC))

    body = client.get("/api/tickers/NEW/price", headers=auth_headers).json()

    assert (body["kind"], body["price"], body["close_date"]) == ("quote", 11.6, None)


def test_a_symbol_with_neither_a_quote_nor_bars_is_invalid(
    client: TestClient, auth_headers: dict
) -> None:
    response = client.get("/api/tickers/ZZZ/price", headers=auth_headers)

    assert response.status_code == 200
    assert response.json() == {
        "symbol": "ZZZ", "price": None, "currency": None, "valid": False,
        "kind": None, "as_of": None, "close_date": None,
    }


def test_batch_prices_answer_every_symbol(
    client: TestClient, auth_headers: dict, fake_quotes: FakeQuotes
) -> None:
    fake_quotes.set_quote("ASML", 850.5, "EUR", as_of=datetime(2026, 12, 14, 9, 50, 3, tzinfo=UTC))
    fake_quotes.set_quote("NVDA", 130.0, "USD", as_of=datetime(2026, 12, 14, 8, 50, 1, tzinfo=UTC))

    response = client.post(
        "/api/tickers/prices", json={"symbols": ["asml", "NVDA", "ZZZ"]}, headers=auth_headers
    )

    assert response.status_code == 200
    assert response.json() == {
        "prices": {
            "ASML": {"price": 850.5, "currency": "EUR", "valid": True, "as_of": "2026-12-14T09:50:03Z"},
            "NVDA": {"price": 130.0, "currency": "USD", "valid": True, "as_of": "2026-12-14T08:50:01Z"},
            "ZZZ": {"price": None, "currency": None, "valid": False, "as_of": None},
        }
    }
