"""The Yahoo adapter's batch-price path must not hold a DB connection across its network calls.

This is what exhausted the pool in production: enough concurrent /prices
requests, each sitting on a yfinance round-trip with a checked-out connection,
and every other endpoint — including the auth dependency behind /me and
/login — blocked until it timed out with
"QueuePool limit of size 5 overflow 10 reached".
"""

from unittest.mock import patch

from sqlalchemy.orm import Session

from asistrader.market_data.quotes import Quote, yahoo
from asistrader.market_data.quotes.yahoo import YahooQuotes
from asistrader.models.db import Ticker


def test_connection_is_released_before_yfinance_is_called(
    db_session: Session,
) -> None:
    """By the time the network call happens, the session must hold no
    connection — i.e. it is back in the pool and usable by other requests."""
    db_session.add(Ticker(symbol="AAPL", currency="USD"))
    db_session.commit()
    yahoo.clear_cache()

    held_during_fetch: list[bool] = []

    def record_and_return(symbols, currencies):
        # `in_transaction()` is True exactly while a connection is checked out.
        held_during_fetch.append(db_session.in_transaction())
        return {s: Quote(s, 1.0, "USD", None) for s in symbols}

    with patch.object(yahoo, "_fetch_chunk", side_effect=record_and_return):
        YahooQuotes(db_session).get_quotes(["AAPL"])

    assert held_during_fetch == [False], (
        "a DB connection was still checked out while waiting on yfinance"
    )


def test_currencies_still_come_from_the_database(db_session: Session) -> None:
    """Releasing the connection must not cost us the currency lookup."""
    db_session.add(Ticker(symbol="MTS.MC", currency="EUR"))
    db_session.commit()
    yahoo.clear_cache()

    seen: dict = {}

    def capture(symbols, currencies):
        seen.update(currencies)
        return {s: Quote(s, 1.0, currencies.get(s), None) for s in symbols}

    with patch.object(yahoo, "_fetch_chunk", side_effect=capture):
        result = YahooQuotes(db_session).get_quotes(["MTS.MC"])

    assert seen == {"MTS.MC": "EUR"}
    assert result.quotes["MTS.MC"].currency == "EUR"


def test_works_without_a_session(db_session: Session) -> None:
    """The db-less path is unaffected."""
    yahoo.clear_cache()
    with patch.object(
        yahoo,
        "_fetch_chunk",
        side_effect=lambda symbols, currencies: {
            s: Quote(s, 2.0, None, None) for s in symbols
        },
    ):
        result = YahooQuotes(None).get_quotes(["NVDA"])

    assert result.quotes["NVDA"].price == 2.0
