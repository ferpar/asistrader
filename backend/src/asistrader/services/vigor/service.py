"""Vigor of the series AsisTrader measures: instruments and Benchmarks (their
adjusted closes, through the Bars port), Basket Indexes and Portfolio
Performance Indexes. One formula over one window for all of them.

Every function takes `as_of` (default today) and only reads the series up to
it, so the daily history (ADR 0006) is the same call once per day.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy.orm import Session

from asistrader import market_data
from asistrader.market_data import Bars
from asistrader.services import basket_service, portfolio_service
from asistrader.services.portfolio_computation_service import instruments_of
from asistrader.services.vigor.score import Vigor, vigor_of_closes

#: Calendar days of a series behind a Vigor, ending on its day: the radar's
#: indicator window (`frontend/src/domain/shared/marketDataWindow.ts`), about
#: 275 sessions, enough for the 200-day SMA and regression. The RSI's Wilder
#: smoothing and its pivots read the whole window, so the window is fixed
#: rather than "whatever is stored". It is part of the bounds version, so a
#: new window must be regenerated into the Vigor parity fixture too
#: (`frontend/scripts/generateVigorParity.ts`).
VIGOR_WINDOW_DAYS = 400


@dataclass(frozen=True)
class SeriesVigor:
    """A series' Vigor; `as_of` is its last point in the window (None
    without points)."""

    as_of: date | None
    vigor: Vigor


def window_start(as_of: date) -> date:
    """The first day of the window ending on `as_of`."""
    return as_of - timedelta(days=VIGOR_WINDOW_DAYS)


def basket_index_start(as_of: date) -> date:
    """Where a Basket Index scored on `as_of` is read from: the window start
    of the first day of `as_of`'s year, so every day of a year scores its
    Basket Indexes from the same read (ADR 0006).

    A Basket Index is chained from just before the day it's read from (see
    `basket_service.indexes_of`). Read from another start, its levels differ
    by a constant factor, which Vigor ignores but floating point doesn't: one
    start per year lets the history compute a year of days from one read and
    still store exactly the live Vigor of each day."""
    return window_start(date(as_of.year, 1, 1))


def series_vigor(points: Sequence[tuple[date, float]], as_of: date | None = None) -> SeriesVigor:
    """Vigor of a dated series (oldest first) on `as_of`, from its points in
    the window ending that day. Indicators are scale-free, so a series need
    not start at any particular level (an index trimmed without rebasing)."""
    day = as_of or date.today()
    start = window_start(day)
    window = [(d, v) for d, v in points if start <= d <= day]
    return SeriesVigor(
        as_of=window[-1][0] if window else None,
        vigor=vigor_of_closes([v for _, v in window]),
    )


def instrument_vigor(
    bars: Bars, symbols: Sequence[str], as_of: date | None = None
) -> dict[str, SeriesVigor]:
    """Each Symbol's Vigor on `as_of` (default today), keyed by upper-cased
    Symbol: an instrument, or a Benchmark (an index Instrument, whose
    adjusted close is its close).

    Measured on adjusted closes (ADR 0002). Each Symbol is scored on its own
    closes only, so its Vigor doesn't depend on what else is asked for.
    """
    day = as_of or date.today()
    closes = bars.get_closes(symbols, start=window_start(day), end=day)
    return {
        key: series_vigor(closes[key].adjusted(), day)
        for key in dict.fromkeys(s.upper() for s in symbols)
    }


def basket_vigor(db: Session, user_id: int, as_of: date | None = None) -> dict[int, SeriesVigor]:
    """Every visible Basket's Vigor on `as_of`, keyed by Basket id, on its
    Basket Index (built from the members' adjusted closes, read from
    `basket_index_start`)."""
    day = as_of or date.today()
    indexes = basket_service.get_visible_basket_indexes(db, user_id, basket_index_start(day))
    return {
        basket_id: series_vigor(list(zip(dates, levels)), day)
        for basket_id, (dates, levels) in indexes.items()
    }


def portfolio_vigor(
    db: Session, user_id: int, portfolio_id: int, as_of: date | None = None
) -> SeriesVigor:
    """A Portfolio's Vigor on `as_of`, on its Performance Index (Holdings
    only, time-weighted). Raises `PortfolioNotFoundError` for a Portfolio the
    user can't see.

    The Performance Index runs to any day asked for, valuing days after the
    last stored bar at that bar's close (today, before its session is
    finished). Those days aren't sessions, and would read as 0% days in the
    change and the RSI, so the series ends on the last day on or before
    `as_of` with a stored bar for any of the Portfolio's instruments: the
    last finished session, as an instrument's own closes end. A genuinely
    flat last session is kept. Holidays inside the series stay flat, as in a
    Basket Index.
    """
    day = as_of or date.today()
    portfolio = portfolio_service.get_portfolio(db, user_id, portfolio_id)
    last = last_session(market_data.bars(db), instruments_of(db, portfolio.id), day)
    if last is None:
        return series_vigor([], day)
    history = portfolio_service.get_history(db, user_id, portfolio_id, window_start(day), last)
    return series_vigor(list(zip(history.dates, history.performance_index)), day)


def last_session(bars: Bars, symbols: Iterable[str], as_of: date) -> date | None:
    """The last day on or before `as_of` with a stored bar for any of
    `symbols`, or None when none has one."""
    found = bars.get_bars_before(sorted(symbols), as_of + timedelta(days=1)).values()
    return max((bar.date for bar in found if bar is not None), default=None)
