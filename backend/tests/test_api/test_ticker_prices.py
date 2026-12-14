"""The trade form's price and the batch prices read Quotes through the port."""

from fastapi.testclient import TestClient

from asistrader.market_data.quotes.fake import FakeQuotes


def test_price_of_a_quoted_symbol(
    client: TestClient, auth_headers: dict, fake_quotes: FakeQuotes
) -> None:
    fake_quotes.set_quote("ASML", 850.5, "EUR")

    response = client.get("/api/tickers/asml/price", headers=auth_headers)

    assert response.status_code == 200
    assert response.json() == {
        "symbol": "ASML", "price": 850.5, "currency": "EUR", "valid": True,
    }


def test_price_of_an_unpriced_symbol_is_invalid(client: TestClient, auth_headers: dict) -> None:
    response = client.get("/api/tickers/ZZZ/price", headers=auth_headers)

    assert response.status_code == 200
    assert response.json() == {"symbol": "ZZZ", "price": None, "currency": None, "valid": False}


def test_batch_prices_answer_every_symbol(
    client: TestClient, auth_headers: dict, fake_quotes: FakeQuotes
) -> None:
    fake_quotes.set_quote("ASML", 850.5, "EUR")
    fake_quotes.set_quote("NVDA", 130.0, "USD")

    response = client.post(
        "/api/tickers/prices", json={"symbols": ["asml", "NVDA", "ZZZ"]}, headers=auth_headers
    )

    assert response.status_code == 200
    assert response.json() == {
        "prices": {
            "ASML": {"price": 850.5, "currency": "EUR", "valid": True},
            "NVDA": {"price": 130.0, "currency": "USD", "valid": True},
            "ZZZ": {"price": None, "currency": None, "valid": False},
        }
    }
