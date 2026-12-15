"""The FX contract: what every FX adapter must do (ADR 0005).

Each adapter is driven through a harness that knows how to make its source
hold a rate (`given_rate`). The assertions only use the port, so they hold
for every adapter alike. The Yahoo adapter reads the `fx_rates` table of the
test database — no network.

To add an adapter, add a harness and list it in `ADAPTERS`.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date

import pytest
from sqlalchemy.orm import Session

from asistrader.market_data.fx import Fx, FxRate, FxRateUnavailable
from asistrader.market_data.fx.fake import FakeFx
from asistrader.market_data.fx.service import ServiceFx
from asistrader.market_data.fx.yahoo import YahooFx
from asistrader.models.db import FxRate as FxRateRow
from tests.test_market_data.tickbase_stub import TickbaseStub

THU = date(2026, 4, 30)
FRI = date(2026, 5, 1)
SAT = date(2026, 5, 2)
SUN = date(2026, 5, 3)
MON = date(2026, 5, 4)
TUE = date(2026, 5, 5)
WED = date(2026, 5, 6)


class FakeHarness:
    def __init__(self) -> None:
        self._fake = FakeFx()
        self.adapter: Fx = self._fake

    def given_rate(self, currency: str, day: date, rate_to_usd: float) -> None:
        self._fake.set_rate(currency, day, rate_to_usd)


class YahooHarness:
    """The Yahoo adapter bound to a session: rates are rows of `fx_rates`."""

    def __init__(self, db: Session) -> None:
        self._db = db
        self.adapter: Fx = YahooFx(db)

    def given_rate(self, currency: str, day: date, rate_to_usd: float) -> None:
        self._db.add(FxRateRow(currency=currency, date=day, rate_to_usd=rate_to_usd))
        self._db.commit()


class ServiceHarness:
    """The service adapter against a stubbed Tickbase holding the rates."""

    def __init__(self) -> None:
        self._tickbase = TickbaseStub()
        self.adapter: Fx = ServiceFx(self._tickbase.client())

    def given_rate(self, currency: str, day: date, rate_to_usd: float) -> None:
        self._tickbase.given_rate(currency, day, rate_to_usd)


ADAPTERS: dict[str, Callable[[Session], object]] = {
    "fake": lambda db: FakeHarness(),
    "yahoo": YahooHarness,
    "service": lambda db: ServiceHarness(),
}


@pytest.fixture(params=list(ADAPTERS))
def harness(request, db_session: Session):
    return ADAPTERS[request.param](db_session)


# ── One table for every currency and day ──


def test_one_call_returns_every_requested_currency_and_day(harness) -> None:
    for day, eur, gbp in [(MON, 1.10, 1.25), (TUE, 1.11, 1.26), (WED, 1.12, 1.27)]:
        harness.given_rate("EUR", day, eur)
        harness.given_rate("GBP", day, gbp)

    table = harness.adapter.rate_table(["EUR", "GBP"], MON, WED)

    assert table.history("EUR") == (
        FxRate("EUR", MON, 1.10),
        FxRate("EUR", TUE, 1.11),
        FxRate("EUR", WED, 1.12),
    )
    assert [r.rate_to_usd for r in table.history("GBP")] == [1.25, 1.26, 1.27]
    assert table.rate_to_usd("EUR", TUE) == 1.11
    assert table.rate_to_usd("GBP", WED) == 1.27


def test_rates_outside_the_range_are_left_out(harness) -> None:
    harness.given_rate("EUR", THU, 1.09)
    harness.given_rate("EUR", MON, 1.10)
    harness.given_rate("EUR", WED, 1.12)

    table = harness.adapter.rate_table(["EUR"], FRI, TUE)

    assert table.history("EUR") == (FxRate("EUR", MON, 1.10),)
    with pytest.raises(ValueError):
        table.rate_to_usd("EUR", WED)


# ── Dated lookups: the nearest earlier rate within 7 days ──


def test_a_weekend_day_uses_the_last_trading_days_rate(harness) -> None:
    harness.given_rate("EUR", THU, 1.09)
    harness.given_rate("EUR", FRI, 1.10)
    harness.given_rate("EUR", MON, 1.12)

    table = harness.adapter.rate_table(["EUR"], SAT, SUN)

    assert table.rate_to_usd("EUR", SAT) == 1.10
    assert table.rate_to_usd("EUR", SUN) == 1.10


def test_a_holiday_uses_the_previous_trading_days_rate(harness) -> None:
    harness.given_rate("EUR", THU, 1.09)
    harness.given_rate("EUR", MON, 1.12)  # Friday was a holiday: no rate

    table = harness.adapter.rate_table(["EUR"], THU, MON)

    assert table.rate_to_usd("EUR", FRI) == 1.09
    assert table.rate_to_usd("EUR", MON) == 1.12


def test_a_rate_older_than_seven_days_does_not_answer_a_dated_lookup(harness) -> None:
    harness.given_rate("EUR", date(2026, 4, 23), 1.05)
    harness.given_rate("EUR", date(2026, 4, 24), 1.06)

    table = harness.adapter.rate_table(["EUR"], date(2026, 5, 1), date(2026, 5, 2))

    assert table.rate_to_usd("EUR", date(2026, 5, 1)) == 1.06
    with pytest.raises(FxRateUnavailable):
        table.rate_to_usd("EUR", date(2026, 5, 2))


# ── Carried lookups: the latest rate, however old ──


def test_a_carried_lookup_has_no_fallback_window(harness) -> None:
    harness.given_rate("EUR", date(2026, 3, 2), 1.05)
    harness.given_rate("EUR", date(2026, 3, 3), 1.07)

    table = harness.adapter.rate_table(["EUR"], date(2026, 5, 1), date(2026, 5, 4))

    assert table.carried_rate_to_usd("EUR", date(2026, 5, 4)) == 1.07
    assert table.carried_factor("EUR", "USD", date(2026, 5, 4)) == 1.07
    with pytest.raises(FxRateUnavailable):
        table.rate_to_usd("EUR", date(2026, 5, 4))


# ── Missing data ──


def test_an_unknown_currency_is_unavailable_not_an_error(harness) -> None:
    harness.given_rate("EUR", FRI, 1.10)

    table = harness.adapter.rate_table(["EUR", "XYZ"], FRI, MON)

    assert table.history("XYZ") == ()
    assert table.rate_to_usd("EUR", MON) == 1.10
    with pytest.raises(FxRateUnavailable):
        table.rate_to_usd("XYZ", MON)
    with pytest.raises(FxRateUnavailable):
        table.carried_rate_to_usd("XYZ", MON)
    with pytest.raises(FxRateUnavailable):
        table.convert(100.0, "XYZ", "EUR", MON)


def test_a_range_starting_before_any_stored_rate(harness) -> None:
    harness.given_rate("EUR", MON, 1.10)
    harness.given_rate("EUR", TUE, 1.11)

    table = harness.adapter.rate_table(["EUR"], date(2026, 4, 20), WED)

    assert [r.date for r in table.history("EUR")] == [MON, TUE]
    with pytest.raises(FxRateUnavailable):
        table.rate_to_usd("EUR", FRI)
    with pytest.raises(FxRateUnavailable):
        table.carried_rate_to_usd("EUR", FRI)
    assert table.rate_to_usd("EUR", MON) == 1.10
    assert table.carried_rate_to_usd("EUR", WED) == 1.11


# ── USD, sub-units and conversion ──


def test_usd_is_always_one(harness) -> None:
    table = harness.adapter.rate_table(["USD"], FRI, MON)

    assert table.rate_to_usd("USD", SAT) == 1.0
    assert table.carried_rate_to_usd("USD", SAT) == 1.0
    assert table.history("USD") == ()


def test_sub_unit_currencies_use_their_parents_rate(harness) -> None:
    harness.given_rate("GBP", FRI, 1.25)

    table = harness.adapter.rate_table(["GBp", "GBX"], FRI, FRI)

    assert table.rate_to_usd("GBp", FRI) == pytest.approx(0.0125)
    assert table.rate_to_usd("GBX", FRI) == pytest.approx(0.0125)
    assert table.carried_rate_to_usd("GBp", FRI) == pytest.approx(0.0125)


def test_converts_through_usd(harness) -> None:
    harness.given_rate("EUR", FRI, 1.10)
    harness.given_rate("GBP", FRI, 1.25)

    table = harness.adapter.rate_table(["EUR", "GBP", "GBp"], FRI, SAT)

    assert table.convert(100.0, "EUR", "USD", SAT) == pytest.approx(110.0)
    assert table.convert(110.0, "USD", "EUR", SAT) == pytest.approx(100.0)
    assert table.convert(100.0, "EUR", "GBP", FRI) == pytest.approx(88.0)
    assert table.convert(1000.0, "GBp", "EUR", FRI) == pytest.approx(12.5 / 1.10)
    assert table.carried_factor("EUR", "GBP", SAT) == pytest.approx(0.88)


def test_a_currency_converts_to_itself_without_a_rate(harness) -> None:
    table = harness.adapter.rate_table(["EUR"], FRI, FRI)

    assert table.convert(100.0, "EUR", "EUR", FRI) == 100.0
    assert table.carried_factor("EUR", "EUR", FRI) == 1.0
