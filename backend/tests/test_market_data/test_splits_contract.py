"""The Splits contract: what every Splits adapter must do (ADR 0005).

Each adapter is driven through a harness that knows how to make its source
record a split (`given_split`). The assertions only use the port, so they
hold for every adapter alike. The Yahoo adapter reads the test database; the
service adapter a stubbed Tickbase (`tickbase_stub`).

To add an adapter, add a harness and list it in `ADAPTERS`.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from asistrader.market_data.splits import Split, Splits
from asistrader.market_data.splits.fake import FakeSplits
from asistrader.market_data.splits.service import ServiceSplits
from asistrader.market_data.splits.yahoo import YahooSplits
from asistrader.models.db import Benchmark, Ticker, TickerSplit
from tests.test_market_data.tickbase_stub import TickbaseStub


class FakeHarness:
    def __init__(self) -> None:
        self._fake = FakeSplits()
        self.adapter: Splits = self._fake

    def given_split(self, symbol: str, day: date, ratio: str) -> None:
        self._fake.add_split(symbol, day, ratio)

    def given_index(self, symbol: str) -> None:
        pass


class YahooHarness:
    def __init__(self, db: Session) -> None:
        self._db = db
        self.adapter: Splits = YahooSplits(db)

    def given_split(self, symbol: str, day: date, ratio: str) -> None:
        if self._db.get(Ticker, symbol) is None:
            self._db.add(Ticker(symbol=symbol))
        self._db.add(TickerSplit(ticker=symbol, date=day, ratio=Decimal(ratio)))
        self._db.commit()

    def given_index(self, symbol: str) -> None:
        self._db.add(Benchmark(symbol=symbol))
        self._db.commit()


class ServiceHarness:
    """The service adapter against a stubbed Tickbase, which answers ratios
    as numbers."""

    def __init__(self) -> None:
        self._tickbase = TickbaseStub()
        self.adapter: Splits = ServiceSplits(self._tickbase.client())

    def given_split(self, symbol: str, day: date, ratio: str) -> None:
        self._tickbase.given_split(symbol, day, float(ratio))

    def given_index(self, symbol: str) -> None:
        self._tickbase.given_tracked(symbol)


ADAPTERS: dict[str, Callable[[Session], object]] = {
    "fake": lambda db: FakeHarness(),
    "yahoo": YahooHarness,
    "service": lambda db: ServiceHarness(),
}


@pytest.fixture(params=list(ADAPTERS))
def harness(request, db_session: Session) -> Iterator:
    yield ADAPTERS[request.param](db_session)


def test_a_symbols_splits_come_in_date_order(harness) -> None:
    harness.given_split("AAA", date(2024, 6, 10), "4")
    harness.given_split("AAA", date(2020, 8, 31), "2")

    assert harness.adapter.get_splits(["AAA"]) == {
        "AAA": (
            Split(date(2020, 8, 31), Decimal("2")),
            Split(date(2024, 6, 10), Decimal("4")),
        )
    }


def test_a_reverse_split_keeps_its_fractional_ratio(harness) -> None:
    harness.given_split("AAA", date(2023, 3, 1), "0.1")

    [split] = harness.adapter.get_splits(["AAA"])["AAA"]

    assert split.ratio == Decimal("0.1")
    assert isinstance(split.ratio, Decimal)


def test_one_call_answers_every_symbol(harness) -> None:
    harness.given_split("AAA", date(2024, 1, 2), "2")
    harness.given_split("BBB", date(2024, 1, 3), "3")
    harness.given_index("^IDX")

    splits = harness.adapter.get_splits(["AAA", "bbb", "^IDX", "ZZZ"])

    assert splits == {
        "AAA": (Split(date(2024, 1, 2), Decimal("2")),),
        "BBB": (Split(date(2024, 1, 3), Decimal("3")),),
        "^IDX": (),
        "ZZZ": (),
    }


def test_no_symbols_is_an_empty_answer(harness) -> None:
    assert harness.adapter.get_splits([]) == {}
