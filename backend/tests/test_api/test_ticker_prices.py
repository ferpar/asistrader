"""The trade form's price and the batch prices read Quotes through the port,
each with the time it was taken (`as_of`, UTC)."""

from datetime import UTC, datetime

from fastapi.testclient import TestClient

from asistrader.market_data.quotes.fake import FakeQuotes


def test_price_of_a_quoted_symbol(
    client: TestClient, auth_headers: dict, fake_quotes: FakeQuotes
) -> None:
    fake_quotes.set_quote("ASML", 850.5, "EUR", as_of=datetime(2026, 12, 14, 9, 50, 3, tzinfo=UTC))

    response = client.get("/api/tickers/asml/price", headers=auth_headers)

    assert response.status_code == 200
    assert response.json() == {
        "symbol": "ASML", "price": 850.5, "currency": "EUR", "valid": True,
        "as_of": "2026-12-14T09:50:03Z",
    }


def test_price_of_an_unpriced_symbol_is_invalid(client: TestClient, auth_headers: dict) -> None:
    response = client.get("/api/tickers/ZZZ/price", headers=auth_headers)

    assert response.status_code == 200
    assert response.json() == {
        "symbol": "ZZZ", "price": None, "currency": None, "valid": False, "as_of": None,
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
