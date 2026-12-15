"""The Quotes contract: what every Quotes adapter must do (ADR 0005).

Each adapter is driven through a harness that knows how to make its source
"know" a price (`given_quote`) or fail (`given_outage`). The assertions only
use the port, so they hold for every adapter alike. The Yahoo adapter runs
against a stubbed yfinance and the service adapter against a stubbed Tickbase
— no network.

To add an adapter, add a harness and list it in `ADAPTERS`.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator

import pandas as pd
import pytest
from sqlalchemy.orm import Session

from asistrader.market_data.quotes import Quote, QuoteBatch, Quotes
from asistrader.market_data.quotes import yahoo
from asistrader.market_data.quotes.fake import FakeQuotes
from asistrader.market_data.quotes.service import ServiceQuotes
from asistrader.market_data.quotes.yahoo import YahooQuotes
from asistrader.models.db import Ticker
from tests.test_market_data.tickbase_stub import TickbaseStub


class FakeHarness:
    def __init__(self) -> None:
        self._fake = FakeQuotes()
        self.adapter: Quotes = self._fake

    def given_quote(self, symbol: str, price: float, currency: str) -> None:
        self._fake.set_quote(symbol, price, currency)

    def given_outage(self) -> None:
        self._fake.available = False


class _StubYfinance:
    """Just enough of the `yfinance` module for the Yahoo adapter's quote paths."""

    def __init__(self) -> None:
        self.prices: dict[str, tuple[float, str]] = {}
        self.down = False

    def download(self, tickers: list[str], **_kwargs) -> pd.DataFrame:
        if self.down:
            raise ConnectionError("Yahoo is down")
        known = [s for s in tickers if s in self.prices]
        if not known:
            return pd.DataFrame()
        index = pd.DatetimeIndex(["2026-05-04"])
        if len(tickers) == 1:
            p = self.prices[known[0]][0]
            return pd.DataFrame(
                {"Open": [p], "High": [p], "Low": [p], "Close": [p], "Volume": [1000]},
                index=index,
            )
        cols = pd.MultiIndex.from_product([known, ["Open", "High", "Low", "Close", "Volume"]])
        row: list[float] = []
        for sym in known:
            p = self.prices[sym][0]
            row.extend([p, p, p, p, 1000])
        return pd.DataFrame([row], columns=cols, index=index)

    def Ticker(self, symbol: str):  # noqa: N802 — mirrors yfinance's API
        stub = self

        class _Ticker:
            @property
            def fast_info(self) -> dict:
                if stub.down:
                    raise ConnectionError("Yahoo is down")
                if symbol not in stub.prices:
                    return {}
                price, currency = stub.prices[symbol]
                return {"lastPrice": price, "currency": currency}

        return _Ticker()


class YahooHarness:
    """The Yahoo adapter bound to a session, as the app uses it: currencies of
    known instruments come from the `tickers` table."""

    def __init__(self, db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
        self._db = db
        self._yf = _StubYfinance()
        monkeypatch.setattr(yahoo, "yf", self._yf)
        yahoo.clear_cache()
        self.adapter: Quotes = YahooQuotes(db)

    def given_quote(self, symbol: str, price: float, currency: str) -> None:
        self._yf.prices[symbol] = (price, currency)
        self._db.add(Ticker(symbol=symbol, currency=currency))
        self._db.commit()

    def given_outage(self) -> None:
        self._yf.down = True


class ServiceHarness:
    """The service adapter talking to a stubbed Tickbase."""

    def __init__(self) -> None:
        self._tickbase = TickbaseStub()
        self.adapter: Quotes = ServiceQuotes(self._tickbase.client())

    def given_quote(self, symbol: str, price: float, currency: str) -> None:
        self._tickbase.given_quote(symbol, price, currency)

    def given_outage(self) -> None:
        self._tickbase.down = True


ADAPTERS: dict[str, Callable[..., object]] = {
    "fake": lambda db, monkeypatch: FakeHarness(),
    "yahoo": YahooHarness,
    "service": lambda db, monkeypatch: ServiceHarness(),
}


@pytest.fixture(params=list(ADAPTERS))
def harness(request, db_session: Session, monkeypatch: pytest.MonkeyPatch) -> Iterator:
    yield ADAPTERS[request.param](db_session, monkeypatch)
    yahoo.clear_cache()


# ── get_quotes ──


def test_quotes_a_known_symbol(harness) -> None:
    harness.given_quote("AAA", 10.5, "USD")

    batch = harness.adapter.get_quotes(["AAA"])

    assert batch == QuoteBatch(quotes={"AAA": Quote("AAA", 10.5, "USD")}, unpriced=())


def test_carries_each_symbols_currency(harness) -> None:
    harness.given_quote("AAA", 10.0, "USD")
    harness.given_quote("BBB", 20.0, "EUR")

    batch = harness.adapter.get_quotes(["AAA", "BBB"])

    assert batch.quotes == {
        "AAA": Quote("AAA", 10.0, "USD"),
        "BBB": Quote("BBB", 20.0, "EUR"),
    }


def test_reports_symbols_it_cannot_price(harness) -> None:
    harness.given_quote("AAA", 10.0, "USD")
    harness.given_quote("BBB", 20.0, "USD")

    batch = harness.adapter.get_quotes(["AAA", "ZZZ", "BBB", "YYY"])

    assert set(batch.quotes) == {"AAA", "BBB"}
    assert batch.unpriced == ("ZZZ", "YYY")


def test_matches_symbols_case_insensitively_and_reports_them_upper_cased(harness) -> None:
    harness.given_quote("AAA", 10.0, "USD")
    harness.given_quote("BBB", 20.0, "USD")

    batch = harness.adapter.get_quotes(["aaa", "Bbb", "zzz"])

    assert set(batch.quotes) == {"AAA", "BBB"}
    assert batch.quotes["AAA"].symbol == "AAA"
    assert batch.unpriced == ("ZZZ",)
    assert batch.get("aaa") == batch.quotes["AAA"]


def test_no_symbols_is_an_empty_batch(harness) -> None:
    assert harness.adapter.get_quotes([]) == QuoteBatch()


def test_an_outage_is_reported_not_raised(harness) -> None:
    harness.given_quote("AAA", 10.0, "USD")
    harness.given_outage()

    batch = harness.adapter.get_quotes(["AAA", "BBB"])

    assert batch.quotes == {}
    assert batch.unpriced == ("AAA", "BBB")


# ── get_quote ──


def test_quotes_one_known_symbol(harness) -> None:
    harness.given_quote("AAA", 10.5, "EUR")

    assert harness.adapter.get_quote("AAA") == Quote("AAA", 10.5, "EUR")


def test_one_unknown_symbol_is_none(harness) -> None:
    assert harness.adapter.get_quote("ZZZ") is None


def test_one_symbol_is_matched_case_insensitively(harness) -> None:
    harness.given_quote("AAA", 10.0, "USD")

    assert harness.adapter.get_quote("aaa") == Quote("AAA", 10.0, "USD")


def test_one_symbol_during_an_outage_is_none(harness) -> None:
    harness.given_quote("AAA", 10.0, "USD")
    harness.given_outage()

    assert harness.adapter.get_quote("AAA") is None
