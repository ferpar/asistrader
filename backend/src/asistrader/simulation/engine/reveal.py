"""The Reveal's scores (#155, ADR 0011): total-return indexes of a Simulated
Portfolio and of its baselines, from their fills.

One method for the Player and every baseline, so they compare on the same
footing. An index is the portfolio's value (Cash plus positions) against its
capital, 100 on the start date, in the Simulation's currency:

  * **From the fill price.** A Buy fills at a session's open. Its position
    is worth its fill value (units × open) at the open, and moves with the
    raw price to that session's close. (The Portfolio code's Performance
    Index chains from the fill session's close, so it would drop that
    open-to-close move: it isn't reused here.)
  * **Total return after that.** From the fill session's close on, a
    position follows its adjusted closes (ADR 0002): dividends are
    reinvested. Each day's value is converted at that day's carried FX rate.
  * **Cash earns nothing.** A Buy's cost (fee included) leaves Cash; a Sell
    sells a fraction of the position at the session's open, its dividends
    reinvested up to then, net of the fee, into Cash.

Internally a position is `q` units of a total-return price: `close × g`,
where `g = adj_close / close` is the bar's dividend factor (carried over a
bar without one, 1 before the first). So its value on a day is
`q × close × g` of its last bar on or before that day, and a Buy of `u`
units adds `u / g` of the fill session.

Baselines (`next_session_buys`) fill under the Player's rules: each
instrument at the open of its first session after the start date, with the
same fee and capital, or not at all (that share stays Cash) when it has no
usable open by the end, or no FX rate that day. Their units are fractional,
so they are fully invested whatever the mode (they aren't shown as trades).

Everything comes in as plain data: bars (in any one Split basis per Symbol,
as stored), each Symbol's currency and an FX rate table covering the
calendar and the fills.
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from asistrader.market_data.bars import Bar
from asistrader.market_data.fx import FxRateTable, FxRateUnavailable

#: An index's level on the start date.
BASE = 100.0


@dataclass(frozen=True)
class Buy:
    """A filled Buy: `cost` is the Cash it took, fee included, in the
    index's currency; `invested` the units' value at the fill price (units ×
    open), in the instrument's currency."""

    day: date
    symbol: str
    cost: float
    invested: float


@dataclass(frozen=True)
class Sell:
    """A filled Sell of `fraction` (0 to 1) of the position held, at the
    session's open, net of `fee` (a fraction of its value)."""

    day: date
    symbol: str
    fraction: float
    fee: float


Fill = Buy | Sell


@dataclass(frozen=True)
class Index:
    """A portfolio's daily index on `dates` (`BASE` on the first)."""

    dates: tuple[date, ...]
    values: tuple[float, ...]

    @property
    def total_return(self) -> float:
        """The last level against the first: 0.05 for 5%."""
        if not self.values:
            return 0.0
        return self.values[-1] / BASE - 1


def excess_return(index: Index, baseline: Index) -> float:
    """`index`'s total return less `baseline`'s."""
    return index.total_return - baseline.total_return


class _Series:
    """One Symbol's bars, with each bar's dividend factor."""

    def __init__(self, bars: Sequence[Bar]) -> None:
        self.bars = sorted(bars, key=lambda b: b.date)
        self.dates = [b.date for b in self.bars]
        self.factors: list[float] = []
        g = next((b.adj_close / b.close for b in self.bars if _has_factor(b)), 1.0)
        for b in self.bars:
            if _has_factor(b):
                g = b.adj_close / b.close
            self.factors.append(g)
        self._closed = [i for i, b in enumerate(self.bars) if b.close is not None]
        self._closed_dates = [self.dates[i] for i in self._closed]

    def on(self, day: date) -> int | None:
        """The index of the bar on `day`, or None."""
        i = bisect_right(self.dates, day) - 1
        return i if i >= 0 and self.dates[i] == day else None

    def price(self, day: date) -> float | None:
        """The total-return price (`close × g`) of the last bar on or before
        `day` with a close, or None before any."""
        j = bisect_right(self._closed_dates, day) - 1
        if j < 0:
            return None
        i = self._closed[j]
        return self.bars[i].close * self.factors[i]


def _has_factor(bar: Bar) -> bool:
    return bar.close is not None and bar.close > 0 and bar.adj_close is not None


def _fill_bar(series: _Series | None, fill: Fill) -> tuple[Bar, float]:
    i = None if series is None else series.on(fill.day)
    if series is None or i is None or series.bars[i].open is None or series.bars[i].open <= 0:
        raise ValueError(f"{fill.symbol} has no opening price on {fill.day.isoformat()}")
    return series.bars[i], series.factors[i]


def total_return_index(
    calendar: Sequence[date],
    bars: Mapping[str, Sequence[Bar]],
    currency_of: Mapping[str, str],
    table: FxRateTable,
    currency: str,
    capital: float,
    fills: Sequence[Fill],
) -> Index:
    """The index of a portfolio of `capital` in `currency` that made
    `fills`, on each day of `calendar` (the first is the start date, before
    any fill). Within a day, Sells fill before Buys, as the Simulation's
    orders do. Fills after the last day don't count.

    Raises `ValueError` for a fill on a day its Symbol has no open, and
    `FxRateUnavailable` when a day can't be converted."""
    if capital <= 0:
        raise ValueError("The capital must be positive")
    series = {s.upper(): _Series(b) for s, b in bars.items()}
    ordered = sorted(fills, key=lambda f: (f.day, 0 if isinstance(f, Sell) else 1))
    cash = capital
    held: dict[str, float] = {}
    values: list[float] = []
    k = 0
    for day in calendar:
        while k < len(ordered) and ordered[k].day <= day:
            fill = ordered[k]
            k += 1
            symbol = fill.symbol.upper()
            bar, g = _fill_bar(series.get(symbol), fill)
            if isinstance(fill, Buy):
                cash -= fill.cost
                held[symbol] = held.get(symbol, 0.0) + fill.invested / bar.open / g
            else:
                q = held.get(symbol, 0.0)
                fraction = min(max(fill.fraction, 0.0), 1.0)
                fx = table.carried_factor(currency_of[symbol], currency, fill.day)
                cash += fraction * q * g * bar.open * fx * (1 - fill.fee)
                held[symbol] = q * (1 - fraction)
        value = cash
        for symbol, q in held.items():
            if q:
                price = series[symbol].price(day)
                if price is not None:
                    value += q * price * table.carried_factor(currency_of[symbol], currency, day)
        values.append(BASE * value / capital)
    return Index(tuple(calendar), tuple(values))


def next_session_buys(
    symbols: Sequence[str],
    bars: Mapping[str, Sequence[Bar]],
    currency_of: Mapping[str, str],
    table: FxRateTable,
    currency: str,
    after: date,
    until: date,
    amount: float,
    fee: float,
) -> list[Buy]:
    """A Buy of `amount` (in `currency`, fee included) of each of `symbols`
    at the open of its first session after `after`, on or before `until`:
    fractional units, the Player's fee. A Symbol whose first session there
    has no usable open, or no FX rate, isn't bought (as an order closed
    unfilled), and neither is one without a session."""
    buys: list[Buy] = []
    for symbol in symbols:
        key = symbol.upper()
        session = next((b for b in bars.get(key, ()) if after < b.date <= until), None)
        if session is None or session.open is None or session.open <= 0:
            continue
        try:
            fx = table.carried_factor(currency_of[key], currency, session.date)
        except FxRateUnavailable:
            continue
        buys.append(Buy(day=session.date, symbol=key, cost=amount, invested=amount / (1 + fee) / fx))
    return buys


def equal_weight_index(
    calendar: Sequence[date],
    bars: Mapping[str, Sequence[Bar]],
    currency_of: Mapping[str, str],
    table: FxRateTable,
    currency: str,
    capital: float,
    fee: float,
    symbols: Sequence[str],
) -> Index:
    """A baseline's index: `capital` split equally over `symbols`, each
    share bought at its next session's open after the first day of
    `calendar` (the start date) and held to the last (`next_session_buys`).
    All Cash, flat at `BASE`, without symbols."""
    symbols = list(dict.fromkeys(s.upper() for s in symbols))
    buys: list[Buy] = []
    if symbols and calendar:
        buys = next_session_buys(
            symbols, bars, currency_of, table, currency, calendar[0], calendar[-1], capital / len(symbols), fee
        )
    return total_return_index(calendar, bars, currency_of, table, currency, capital, buys)
