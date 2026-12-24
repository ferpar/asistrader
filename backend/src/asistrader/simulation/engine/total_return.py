"""Total-return indexes of a portfolio from its fills (#155, ADR 0011): what
a Reveal scores the Player and its baselines with, and Backtests will.

An index is the portfolio's value (Cash plus positions) against its capital,
`BASE` on the first day of the calendar (the start date), in one currency:

  * **From the fill price.** A Buy fills at a session's open. Its position
    is worth its units × the fill price then, and moves with the raw price
    to that session's close. (The Portfolio code's Performance Index chains
    from the fill session's close, so it would drop that open-to-close
    move: it isn't reused here.)
  * **Total return after that.** From the fill session's close on, a
    position follows its adjusted closes (ADR 0002): dividends are
    reinvested. Each day's value is converted at that day's carried FX rate.
  * **Cash earns nothing.** A Buy's cost (fee included) leaves Cash; a Sell
    sells a fraction of the position at its fill price, with the dividends
    reinvested up to then, net of the fee, into Cash.

**Dividend factor.** A bar's dividend factor is `adj_close / close`. A bar
without one carries the previous bar's; days before a Symbol's first factor
take that first factor (a ratio of factors is all that counts, so this only
keeps the first days undistorted); a Symbol without any has 1. A position
holds total-return units: a Buy of `u` units adds `u / factor` of its day,
and its value on a day is units × price × that day's factor.

**When data is missing.** A position is valued at its latest observed price:
its last close on or before the day, or its last fill's price when that is
more recent (bars missing around a fill), never at 0. Its FX rate is the
table's carried rate, or, when the table has none (or the Symbol's currency
is unknown), the rate recorded with its last fill.

Everything comes in as plain data (`Scoring`): bars in one Split basis per
Symbol (as stored), fills in that same basis, each Symbol's currency and an
FX rate table covering the calendar.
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
class Scoring:
    """What indexes are computed on: the `calendar` (the start date first),
    each Symbol's `bars` and currency (`currency_of`), an FX `table` covering
    the calendar, the index's `currency`, and the `capital` and `fee` (a
    fraction of each fill) a portfolio starts with and pays."""

    calendar: tuple[date, ...]
    bars: Mapping[str, Sequence[Bar]]
    currency_of: Mapping[str, str]
    table: FxRateTable
    currency: str
    capital: float
    fee: float


@dataclass(frozen=True)
class Buy:
    """A filled Buy of `units` at `price` (in the instrument's currency, in
    the bars' Split basis). `cost` is the Cash it took, fee included, in the
    index's currency; `fx` the rate it filled at into that currency, if
    recorded."""

    day: date
    symbol: str
    units: float
    price: float
    cost: float
    fx: float | None = None


@dataclass(frozen=True)
class Sell:
    """A filled Sell of `fraction` (0 to 1) of the position held, at `price`
    (in the instrument's currency, in the bars' Split basis), converted at
    `fx`, net of `fee` (a fraction of its value)."""

    day: date
    symbol: str
    fraction: float
    price: float
    fx: float
    fee: float


Fill = Buy | Sell


def settlement_key(day: date, is_sell: bool, *then: object) -> tuple:
    """How fills settle: by session, Sells before Buys (a session's Sell
    proceeds pay for its Buys), then by `then`."""
    return (day, 0 if is_sell else 1, *then)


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


def _has_factor(bar: Bar) -> bool:
    return bar.close is not None and bar.close > 0 and bar.adj_close is not None


class _Series:
    """One Symbol's bars, with each bar's dividend factor."""

    def __init__(self, bars: Sequence[Bar]) -> None:
        self.bars = sorted(bars, key=lambda b: b.date)
        self.dates = [b.date for b in self.bars]
        first = next((b.adj_close / b.close for b in self.bars if _has_factor(b)), 1.0)
        self.factors: list[float] = []
        factor = first
        for bar in self.bars:
            if _has_factor(bar):
                factor = bar.adj_close / bar.close
            self.factors.append(factor)
        self._first = first
        closed = [i for i, b in enumerate(self.bars) if b.close is not None]
        self._closed = closed
        self._closed_dates = [self.dates[i] for i in closed]

    def dividend_factor(self, day: date) -> float:
        """The dividend factor of the last bar on or before `day`."""
        i = bisect_right(self.dates, day) - 1
        return self.factors[i] if i >= 0 else self._first

    def last_close(self, day: date) -> tuple[date, float] | None:
        """The last close on or before `day`, with its date."""
        j = bisect_right(self._closed_dates, day) - 1
        if j < 0:
            return None
        bar = self.bars[self._closed[j]]
        return bar.date, bar.close


@dataclass
class _Position:
    units: float = 0.0  # total-return units
    filled_on: date | None = None
    fill_price: float = 0.0
    fx: float | None = None  # the rate recorded with the last fill

    def fill(self, fill: Fill) -> None:
        self.filled_on, self.fill_price = fill.day, fill.price
        if fill.fx is not None:
            self.fx = fill.fx


class _Portfolio:
    def __init__(self, scoring: Scoring) -> None:
        self.scoring = scoring
        self.series = {s.upper(): _Series(b) for s, b in scoring.bars.items()}
        self.cash = scoring.capital
        self.positions: dict[str, _Position] = {}

    def _series(self, symbol: str) -> _Series:
        if symbol not in self.series:
            self.series[symbol] = _Series(())
        return self.series[symbol]

    def _fx(self, symbol: str, position: _Position, day: date) -> float:
        currency = self.scoring.currency_of.get(symbol)
        if currency is not None:
            try:
                return self.scoring.table.carried_factor(currency, self.scoring.currency, day)
            except FxRateUnavailable:
                pass
        if position.fx is None:
            raise FxRateUnavailable(f"No FX rate for {symbol} on {day.isoformat()}")
        return position.fx

    def apply(self, fill: Fill) -> None:
        symbol = fill.symbol.upper()
        position = self.positions.setdefault(symbol, _Position())
        factor = self._series(symbol).dividend_factor(fill.day)
        if isinstance(fill, Buy):
            self.cash -= fill.cost
            position.units += fill.units / factor
        else:
            fraction = min(max(fill.fraction, 0.0), 1.0)
            self.cash += fraction * position.units * factor * fill.price * fill.fx * (1 - fill.fee)
            position.units *= 1 - fraction
        position.fill(fill)

    def value(self, day: date) -> float:
        value = self.cash
        for symbol, position in self.positions.items():
            if not position.units:
                continue
            series = self._series(symbol)
            close = series.last_close(day)
            if close is not None and (position.filled_on is None or close[0] >= position.filled_on):
                price = close[1]
            else:
                price = position.fill_price
            value += position.units * price * series.dividend_factor(day) * self._fx(symbol, position, day)
        return value


def total_return_index(scoring: Scoring, fills: Sequence[Fill]) -> Index:
    """The index of a portfolio of `scoring.capital` that made `fills`, on
    each day of `scoring.calendar` (the first is the start date, before any
    fill). Fills settle by `settlement_key`; fills after the last day don't
    count.

    Raises `FxRateUnavailable` when a position can't be converted on a day
    (no rate in the table and none recorded)."""
    if scoring.capital <= 0:
        raise ValueError("The capital must be positive")
    portfolio = _Portfolio(scoring)
    ordered = sorted(fills, key=lambda f: settlement_key(f.day, isinstance(f, Sell)))
    values: list[float] = []
    k = 0
    for day in scoring.calendar:
        while k < len(ordered) and ordered[k].day <= day:
            portfolio.apply(ordered[k])
            k += 1
        values.append(BASE * portfolio.value(day) / scoring.capital)
    return Index(tuple(scoring.calendar), tuple(values))
