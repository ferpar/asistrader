"""The FX port: the value types every adapter returns and the interface every
adapter implements.

Rates are daily, against USD as the anchor: 1 unit of a currency is
`rate_to_usd` USD on that date. Converting between any two currencies
triangulates through USD:

    amount_in_to_ccy = amount × rate_to_usd(from, day) / rate_to_usd(to, day)

Callers ask for one `FxRateTable` covering every currency and day they need
(ADR 0004: a rate table for a range, never a call per conversion), then do
their lookups and conversions on it. The lookup rules live here, on the
table, so they're the same whatever adapter filled it.

Adapters subclass `Fx` explicitly, so the type checker verifies each one
where it is defined.
"""

from bisect import bisect_right
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Protocol

# How far back a dated lookup walks to find a rate (covers long weekends and
# holidays). Carried lookups have no such limit.
MAX_FALLBACK_DAYS = 7

# Sub-unit currencies: not their own FX pair, but a fractional unit of a
# parent currency. yfinance returns 'GBp' for LSE pence quotes (1 GBP = 100
# GBp); 'GBX' is an older alias for the same. They're looked up as their
# parent's rate divided by the divisor. Codes are case-sensitive for this
# reason.
SUBUNIT_CURRENCIES: dict[str, tuple[str, float]] = {
    "GBp": ("GBP", 100.0),
    "GBX": ("GBP", 100.0),
}

ANCHOR = "USD"


def normalize_currency(currency: str) -> tuple[str, float]:
    """(canonical currency, divisor). Identity for non-sub-unit currencies."""
    return SUBUNIT_CURRENCIES.get(currency, (currency, 1.0))


def pairs_for(currencies: Iterable[str]) -> list[str]:
    """The canonical currencies whose rates answer lookups in `currencies`:
    sub-units mapped to their parent, USD (the anchor) dropped, each once."""
    canonical = (normalize_currency(c)[0] for c in currencies)
    return list(dict.fromkeys(c for c in canonical if c != ANCHOR))


class FxRateUnavailable(Exception):
    """No rate can answer a lookup: none stored for the currency on or before
    the day (within the fallback window, for a dated lookup)."""


class FxUnavailableError(Exception):
    """The FX source can't be asked right now (the market-data service is
    down or answered wrongly), so no rate table can be built. Not a missing
    rate: a feature that converts currencies fails on its own, saying market
    data is unavailable, rather than converting with missing rates."""


@dataclass(frozen=True)
class FxRate:
    """One daily rate: 1 unit of `currency` = `rate_to_usd` USD on `date`."""

    currency: str
    date: date
    rate_to_usd: float


@dataclass(frozen=True)
class FxRateTable:
    """Daily rates against USD for some currencies over [start, end].

    `rates` maps each canonical currency to its rates, oldest first: every
    rate dated in [start, end], preceded by the latest one before `start` if
    there is one, so any day of the range can be looked up. A currency with
    no rates at all (unknown, or never synced) is simply absent; looking it
    up raises `FxRateUnavailable`. USD is never stored: it is always 1.

    Lookups must fall within [start, end].
    """

    start: date
    end: date
    rates: Mapping[str, tuple[FxRate, ...]] = field(default_factory=dict)
    _dates: Mapping[str, tuple[date, ...]] = field(
        init=False, repr=False, compare=False, default_factory=dict
    )

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "_dates",
            {ccy: tuple(r.date for r in series) for ccy, series in self.rates.items()},
        )

    @classmethod
    def select(
        cls, start: date, end: date, stored: Mapping[str, Iterable[FxRate]]
    ) -> "FxRateTable":
        """The table for [start, end] out of each currency's stored rates (in
        any order): what an adapter holding every rate in memory returns."""
        rates: dict[str, tuple[FxRate, ...]] = {}
        for currency, series in stored.items():
            ordered = sorted(series, key=lambda r: r.date)
            before = [r for r in ordered if r.date < start][-1:]
            within = [r for r in ordered if start <= r.date <= end]
            if before or within:
                rates[currency] = tuple(before + within)
        return cls(start=start, end=end, rates=rates)

    def _latest(self, currency: str, day: date) -> FxRate | None:
        """The latest stored rate of canonical `currency` on or before `day`."""
        if not self.start <= day <= self.end:
            raise ValueError(
                f"{day.isoformat()} is outside this rate table "
                f"({self.start.isoformat()} to {self.end.isoformat()})"
            )
        dates = self._dates.get(currency, ())
        i = bisect_right(dates, day)
        return self.rates[currency][i - 1] if i else None

    def rate_to_usd(self, currency: str, day: date) -> float:
        """USD per unit of `currency` on `day`: the latest rate on or before
        it, at most `MAX_FALLBACK_DAYS` old (a weekend or holiday answers with
        the last trading day's rate).

        Raises `FxRateUnavailable` when there is none in that window — a sign
        the FX sync hasn't covered the day.
        """
        canonical, divisor = normalize_currency(currency)
        if canonical == ANCHOR:
            return 1.0 / divisor
        rate = self._latest(canonical, day)
        if rate is None or rate.date < day - timedelta(days=MAX_FALLBACK_DAYS):
            raise FxRateUnavailable(
                f"No FX rate for {canonical} on or before {day} within {MAX_FALLBACK_DAYS} days"
            )
        return rate.rate_to_usd / divisor

    def convert(self, amount: float, from_ccy: str, to_ccy: str, day: date) -> float:
        """`amount` of `from_ccy` in `to_ccy`, at `rate_to_usd`'s rates for `day`."""
        if from_ccy == to_ccy:
            return amount
        return amount * self.rate_to_usd(from_ccy, day) / self.rate_to_usd(to_ccy, day)

    def carried_rate_to_usd(self, currency: str, day: date) -> float:
        """USD per unit of `currency` on `day`: the latest rate on or before
        it, however old — for valuing Holdings day by day.

        Raises `FxRateUnavailable` only when there is no earlier rate at all.
        """
        canonical, divisor = normalize_currency(currency)
        if canonical == ANCHOR:
            return 1.0 / divisor
        rate = self._latest(canonical, day)
        if rate is None:
            raise FxRateUnavailable(f"No {canonical} FX rate on or before {day.isoformat()}")
        return rate.rate_to_usd / divisor

    def carried_factor(self, from_ccy: str, to_ccy: str, day: date) -> float:
        """Units of `to_ccy` per unit of `from_ccy` on `day`, at carried rates."""
        if from_ccy == to_ccy:
            return 1.0
        return self.carried_rate_to_usd(from_ccy, day) / self.carried_rate_to_usd(to_ccy, day)

    def history(self, currency: str) -> tuple[FxRate, ...]:
        """The stored rates of `currency` dated within [start, end], oldest
        first. Only stored series have a history: USD and sub-unit codes
        have none."""
        return tuple(r for r in self.rates.get(currency, ()) if r.date >= self.start)


class Fx(Protocol):
    """The FX capability of the market-data port.

    Currency codes are case-sensitive ('GBp' is pence, 'GBP' pounds). A
    currency with no rates is an absent series in the table, never an
    exception.
    """

    def rate_table(
        self, currencies: Sequence[str], start: date, end: date
    ) -> FxRateTable:
        """One table of daily rates for every currency in `currencies` over
        [start, end] (see `FxRateTable`). Sub-unit currencies are served by
        their parent's series.

        Raises `FxUnavailableError` when the source can't be asked."""
        ...
