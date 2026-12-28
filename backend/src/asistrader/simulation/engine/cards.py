"""Radar cards on a past date (ADR 0011).

A card is what the Radar draws for an instrument or a Benchmark, minus
anything about Trades: the Last Close, the SMA structure and its proportion
strip, the average daily changes, the 20/50/200-day regressions, RSI(14) with
its pivots and divergence lines, and (instruments only) the Momentum Score
and Clean Momentum.
It mirrors the frontend's `buildTickerIndicators` and the card components,
and is checked against them on a shared parity fixture
(`frontend/src/domain/radar/__fixtures__/cardParity.json`, checked by
`backend/tests/test_simulation/test_card_parity.py`).

A card stands on a day and sees nothing after it: it is computed from the
closes in the Radar's window ending that day (`CARD_WINDOW_DAYS`), whatever
the Bars source returns. SMAs, regressions and RSI read raw closes, the
Momentum Score and Clean Momentum adjusted ones (ADR 0002), as the frontend
does.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from asistrader.market_data.bars import Bars, CloseSeries
from asistrader.simulation.engine.indicators import (
    CleanMomentum,
    LinearRegression,
    MomentumScore,
    PriceChanges,
    RsiIndicator,
    SmaProportion,
    SmaStructure,
    clean_momentum,
    linear_regression,
    momentum,
    price_changes,
    rsi_indicator,
    sma_proportions,
    sma_structure,
)

#: Calendar days of series behind a card, ending on its day: the Radar's
#: indicator window (`frontend/src/domain/shared/marketDataWindow.ts`), which
#: covers the 253 sessions the Momentum Score's 1-year return needs. The RSI's
#: Wilder smoothing reads the whole window, so the window is fixed.
CARD_WINDOW_DAYS = 400

NO_DATA = "No price data available"


@dataclass(frozen=True)
class LastClose:
    """The close of the latest session on or before the card's day."""

    close: float
    date: date


@dataclass(frozen=True)
class LinearRegressions:
    lr20: LinearRegression
    lr50: LinearRegression
    lr200: LinearRegression


@dataclass(frozen=True)
class RadarCard:
    """An instrument's or Benchmark's Radar card on a day.

    `momentum` and `clean_momentum` are None on a Benchmark card (the Radar
    shows none). A Symbol
    without closes in the window gets `error` and empty sections, as on the
    Radar.
    """

    symbol: str
    last_close: LastClose | None
    sma: SmaStructure
    sma_proportions: list[SmaProportion]
    price_changes: PriceChanges
    linear_regression: LinearRegressions
    rsi: RsiIndicator
    momentum: MomentumScore | None
    clean_momentum: CleanMomentum | None
    error: str | None


def window_start(as_of: date) -> date:
    """The first day of the card window ending on `as_of`."""
    return as_of - timedelta(days=CARD_WINDOW_DAYS)


def radar_card(
    symbol: str, series: CloseSeries, as_of: date, *, benchmark: bool = False
) -> RadarCard:
    """The card of `series` (a Symbol's closes, in date order) on `as_of`,
    from its closes in the window ending that day only."""
    start = window_start(as_of)
    kept = [i for i, d in enumerate(series.dates) if start <= d <= as_of]
    dates = [series.dates[i] for i in kept]
    closes = [series.close[i] for i in kept]
    adj_closes = [series.adj_close[i] for i in kept]

    sma = sma_structure(closes)
    price = closes[-1] if closes else None
    return RadarCard(
        symbol=symbol.upper(),
        last_close=LastClose(closes[-1], dates[-1]) if closes else None,
        sma=sma,
        sma_proportions=sma_proportions(price, sma),
        price_changes=price_changes(closes),
        linear_regression=LinearRegressions(
            *(linear_regression(closes, p) for p in (20, 50, 200))
        ),
        rsi=rsi_indicator(closes, dates),
        momentum=None if benchmark else momentum(adj_closes),
        clean_momentum=None if benchmark else clean_momentum(adj_closes),
        error=None if closes else NO_DATA,
    )


def radar_cards(
    bars: Bars, symbols: Sequence[str], as_of: date, *, benchmark: bool = False
) -> dict[str, RadarCard]:
    """Each Symbol's card on `as_of`, keyed by upper-cased Symbol: an
    instrument's, or with `benchmark` a Benchmark's (an index Instrument's,
    without a Momentum Score or Clean Momentum).

    Raises the port's `BarsUnavailableError` when the Bars source can't be
    asked: a card is never drawn on missing bars.
    """
    closes = bars.get_closes(symbols, start=window_start(as_of), end=as_of)
    return {
        key: radar_card(key, closes[key], as_of, benchmark=benchmark)
        for key in dict.fromkeys(s.upper() for s in symbols)
    }
