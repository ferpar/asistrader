"""The Radar's indicators, ported from the frontend.

A line-for-line port of `frontend/src/domain/radar/indicators.ts`: SMA
structure and its proportion strip, average daily changes, linear
regression, Wilder RSI, RSI pivots and divergence lines, the Momentum Score
and Clean Momentum. The Radar card (`cards`) is built from these, and Vigor's technical
metrics (`asistrader.services.vigor.indicators`) too.

The two sides are kept in step by shared fixtures that both test suites
check: Vigor's (`frontend/src/domain/vigor/__fixtures__/vigorParity.json`)
and the Radar cards' (`frontend/src/domain/radar/__fixtures__/cardParity.json`).
Change one side and the other's parity test fails until the fixtures are
regenerated and the other side follows.

Sums are plain left-to-right loops, as in the TypeScript: Python's `sum()`
compensates floating-point error since 3.12, which would drift from the
frontend in the last bits.

Every function takes closes oldest first and returns None where the
TypeScript returns null.
"""

from collections.abc import Sequence
from dataclasses import dataclass
import datetime
import math
from typing import Literal

# --- Moving averages and changes --------------------------------------------


def _plain_sum(values: Sequence[float]) -> float:
    total = 0.0
    for v in values:
        total += v
    return total


def sma(closes: Sequence[float], period: int) -> float | None:
    """Simple moving average of the last `period` closes."""
    if len(closes) < period:
        return None
    return _plain_sum(closes[-period:]) / period


@dataclass(frozen=True)
class SmaStructure:
    """The SMAs 5/20/50/200 and how they stand against the price.

    `structure` lists price (0) and the SMAs (1-4, shortest first) from
    highest to lowest, so "01234" is a fully bullish stack. `bullish_score`
    counts the 10 pairs of (price, SMA5, SMA20, SMA50, SMA200), taken
    shortest to longest, in bullish order (the shorter above the longer).
    Both None without 200 closes.
    """

    sma5: float | None
    sma20: float | None
    sma50: float | None
    sma200: float | None
    structure: str | None
    bullish_score: int | None


def sma_structure(closes: Sequence[float]) -> SmaStructure:
    """The SMA structure of a series, against its last close."""
    sma5, sma20, sma50, sma200 = (sma(closes, p) for p in (5, 20, 50, 200))
    if sma5 is None or sma20 is None or sma50 is None or sma200 is None:
        return SmaStructure(sma5, sma20, sma50, sma200, None, None)
    price = closes[-1]
    items = [(price, "0"), (sma5, "1"), (sma20, "2"), (sma50, "3"), (sma200, "4")]
    # Stable, as JavaScript's sort: ties keep price-first order.
    structure = "".join(label for _, label in sorted(items, key=lambda it: it[0], reverse=True))
    ordered = [price, sma5, sma20, sma50, sma200]
    score = 0
    for i in range(len(ordered)):
        for j in range(i + 1, len(ordered)):
            if ordered[i] > ordered[j]:
                score += 1
    return SmaStructure(sma5, sma20, sma50, sma200, structure, score)


def bullish_score(closes: Sequence[float]) -> int | None:
    """The SMA structure's bullish score (see `SmaStructure`)."""
    return sma_structure(closes).bullish_score


SmaKey = Literal["P", "5", "20", "50", "200"]


@dataclass(frozen=True)
class SmaProportion:
    """One tick of the SMA proportion strip: the price (P) or an SMA, at
    `position` 0-1 between the lowest and the highest of them (0.5 when they
    are all equal)."""

    key: SmaKey
    value: float
    position: float


def sma_proportions(price: float | None, structure: SmaStructure) -> list[SmaProportion]:
    """The proportion strip's ticks, price first, for the price and the SMAs
    there are; empty with fewer than two (the strip isn't drawn)."""
    present: list[tuple[SmaKey, float]] = [
        (key, value)
        for key, value in (
            ("P", price),
            ("5", structure.sma5),
            ("20", structure.sma20),
            ("50", structure.sma50),
            ("200", structure.sma200),
        )
        if value is not None
    ]
    if len(present) < 2:
        return []
    low = min(v for _, v in present)
    high = max(v for _, v in present)
    span = high - low
    return [
        SmaProportion(key, value, 0.5 if span == 0 else (value - low) / span)
        for key, value in present
    ]


@dataclass(frozen=True)
class AvgChange:
    """Average signed daily change, absolute and as a fraction."""

    abs: float | None
    pct: float | None


def avg_change(closes: Sequence[float], sessions: int) -> AvgChange:
    """Average signed daily change over the last `sessions` sessions (the
    last `sessions + 1` closes, or all of them when fewer). Both None with
    fewer than two closes. Days after a zero close are skipped."""
    window = closes[max(0, len(closes) - sessions - 1) :]
    if len(window) < 2:
        return AvgChange(None, None)
    sum_abs = 0.0
    sum_pct = 0.0
    count = 0
    for i in range(1, len(window)):
        prev = window[i - 1]
        if prev == 0:
            continue
        sum_abs += window[i] - prev
        sum_pct += (window[i] - prev) / prev
        count += 1
    if count == 0:
        return AvgChange(None, None)
    return AvgChange(sum_abs / count, sum_pct / count)


def avg_change_pct(closes: Sequence[float], n: int) -> float | None:
    """Mean daily fractional change over the last `n` changes (fewer when
    the series is shorter), skipping a change from a zero close."""
    return avg_change(closes, n).pct


@dataclass(frozen=True)
class PriceChanges:
    """The card's average daily changes over 50 and 5 sessions."""

    avg_change_50d: float | None
    avg_change_pct_50d: float | None
    avg_change_5d: float | None
    avg_change_pct_5d: float | None


def price_changes(closes: Sequence[float]) -> PriceChanges:
    d50 = avg_change(closes, 50)
    d5 = avg_change(closes, 5)
    return PriceChanges(d50.abs, d50.pct, d5.abs, d5.pct)


# --- Linear regression -------------------------------------------------------

TIR_ANNUALIZATION_DAYS = 365


def annualized_tir(slope_pct: float | None) -> float | None:
    """A per-bar slope fraction scaled to a year (the Trend Rate's unit)."""
    return None if slope_pct is None else slope_pct * TIR_ANNUALIZATION_DAYS


@dataclass(frozen=True)
class LinearRegression:
    """The least-squares line through a window of closes: `slope` per bar in
    price, `slope_pct` as a fraction of the window's mean, `annualized_tir`
    that fraction scaled to a year, and `r2` its fit."""

    slope: float | None
    slope_pct: float | None
    annualized_tir: float | None
    r2: float | None


_NO_REGRESSION = LinearRegression(None, None, None, None)


def linear_regression(closes: Sequence[float], period: int) -> LinearRegression:
    """The regression through the last `period` closes."""
    if period < 2 or len(closes) < period:
        return _NO_REGRESSION
    window = closes[-period:]
    n = len(window)
    mean_y = _plain_sum(window) / n
    mean_x = (n - 1) / 2
    num = 0.0
    den_x = 0.0
    for i in range(n):
        dx = i - mean_x
        num += dx * (window[i] - mean_y)
        den_x += dx * dx
    if den_x == 0:
        return _NO_REGRESSION
    slope = num / den_x
    intercept = mean_y - slope * mean_x
    ss_res = 0.0
    ss_tot = 0.0
    for i in range(n):
        y_hat = intercept + slope * i
        dy = window[i] - mean_y
        ss_res += (window[i] - y_hat) ** 2
        ss_tot += dy * dy
    slope_pct = None if mean_y == 0 else slope / mean_y
    r2 = None if ss_tot == 0 else 1 - ss_res / ss_tot
    return LinearRegression(slope, slope_pct, annualized_tir(slope_pct), r2)


def regression_slope_pct(closes: Sequence[float], period: int) -> float | None:
    """Slope of the least-squares line through the last `period` closes, per
    bar, as a fraction of their mean."""
    return linear_regression(closes, period).slope_pct


# --- RSI ---------------------------------------------------------------------

RSI_PERIOD = 14
RSI_PIVOT_WIDTH = 5
RSI_TOUCH_TOLERANCE = 2
RSI_OVERBOUGHT = 70
RSI_OVERSOLD = 30


def _rsi_from_averages(avg_gain: float, avg_loss: float) -> float:
    if avg_loss == 0:
        return 50.0 if avg_gain == 0 else 100.0
    if avg_gain == 0:
        return 0.0
    return 100 - 100 / (1 + avg_gain / avg_loss)


def rsi_series(closes: Sequence[float], period: int = RSI_PERIOD) -> list[float | None]:
    """Wilder-smoothed RSI aligned with `closes`; None before the seed forms."""
    n = len(closes)
    out: list[float | None] = [None] * n
    if period < 1 or n < period + 1:
        return out
    gain_sum = 0.0
    loss_sum = 0.0
    for i in range(1, period + 1):
        ch = closes[i] - closes[i - 1]
        if ch >= 0:
            gain_sum += ch
        else:
            loss_sum -= ch
    avg_gain = gain_sum / period
    avg_loss = loss_sum / period
    out[period] = _rsi_from_averages(avg_gain, avg_loss)
    for i in range(period + 1, n):
        ch = closes[i] - closes[i - 1]
        gain = ch if ch > 0 else 0.0
        loss = -ch if ch < 0 else 0.0
        avg_gain = (avg_gain * (period - 1) + gain) / period
        avg_loss = (avg_loss * (period - 1) + loss) / period
        out[i] = _rsi_from_averages(avg_gain, avg_loss)
    return out


@dataclass(frozen=True)
class RsiPivot:
    """A confirmed RSI swing at `index` of the series (its `date` when the
    series is dated), with the close extreme around it as `price`."""

    index: int
    rsi: float
    price: float
    date: datetime.date | None = None


def rsi_pivots(
    series: Sequence[float | None],
    closes: Sequence[float],
    w: int = RSI_PIVOT_WIDTH,
    dates: Sequence[datetime.date] | None = None,
) -> tuple[list[RsiPivot], list[RsiPivot]]:
    """Confirmed RSI swing highs and lows: a high strictly exceeds the `w`
    values on each side, a low mirrors it. Each pivot's price is the close
    extreme within ±w (max near a high, min near a low)."""
    highs: list[RsiPivot] = []
    lows: list[RsiPivot] = []
    n = min(len(series), len(closes))
    for i in range(w, n - w):
        v = series[i]
        if v is None:
            continue
        is_high = True
        is_low = True
        for j in range(i - w, i + w + 1):
            if j == i:
                continue
            o = series[j]
            if o is None:
                is_high = False
                is_low = False
                break
            if o >= v:
                is_high = False
            if o <= v:
                is_low = False
        if not is_high and not is_low:
            continue
        extreme = closes[i]
        for j in range(i - w, i + w + 1):
            c = closes[j]
            extreme = max(extreme, c) if is_high else min(extreme, c)
        pivot = RsiPivot(index=i, rsi=v, price=extreme, date=dates[i] if dates else None)
        (highs if is_high else lows).append(pivot)
    return highs, lows


DivergenceStrength = Literal["weak", "moderate", "strong"]


@dataclass(frozen=True)
class DivergenceLine:
    """A divergence's trendline: its pivots in order (the start, the ones
    touching it, then the latest), its RSI slope per bar, the price's
    fractional slope per bar between its ends, and its strength."""

    pivots: list[RsiPivot]
    rsi_slope: float
    price_slope_pct: float
    touch_count: int
    strength: DivergenceStrength


def divergence_line(
    pivots: Sequence[RsiPivot], is_high: bool, touch_tol: float = RSI_TOUCH_TOLERANCE
) -> DivergenceLine | None:
    """The divergence ending at the latest pivot, or None.

    Joins the latest pivot to its hull predecessor (for highs the earlier
    pivot with the least slope to it, for lows the greatest). A divergence
    needs RSI to run against price: lower RSI on a higher high (bearish) or
    higher RSI on a lower low (bullish). Its strength counts the pivots on
    that line, intermediate ones hugging it within `touch_tol` RSI points.
    """
    if len(pivots) < 2:
        return None
    pf = pivots[-1]
    earlier = pivots[:-1]
    start = earlier[0]
    rsi_slope = (pf.rsi - start.rsi) / (pf.index - start.index)
    for k in earlier[1:]:
        s = (pf.rsi - k.rsi) / (pf.index - k.index)
        if (s < rsi_slope) if is_high else (s > rsi_slope):
            rsi_slope = s
            start = k
    if (rsi_slope >= 0) if is_high else (rsi_slope <= 0):
        return None
    price_move = pf.price - start.price
    if (price_move <= 0) if is_high else (price_move >= 0):
        return None
    if start.price == 0:
        return None
    span = pf.index - start.index
    price_slope_pct = price_move / start.price / span
    touching: list[RsiPivot] = []
    for p in earlier:
        if p.index <= start.index or p.index >= pf.index:
            continue
        line_rsi = start.rsi + rsi_slope * (p.index - start.index)
        gap = line_rsi - p.rsi if is_high else p.rsi - line_rsi
        if -1e-6 <= gap <= touch_tol:
            touching.append(p)
    line = [start, *touching, pf]
    touch_count = len(line)
    strength: DivergenceStrength = (
        "strong" if touch_count >= 4 else "moderate" if touch_count == 3 else "weak"
    )
    return DivergenceLine(line, rsi_slope, price_slope_pct, touch_count, strength)


def divergence_strength(
    pivots: Sequence[RsiPivot], is_high: bool, touch_tol: float = RSI_TOUCH_TOLERANCE
) -> DivergenceStrength | None:
    """The strength of the divergence ending at the latest pivot, or None."""
    line = divergence_line(pivots, is_high, touch_tol)
    return line.strength if line else None


@dataclass(frozen=True)
class RsiPivots:
    highs: list[RsiPivot]
    lows: list[RsiPivot]


@dataclass(frozen=True)
class Divergences:
    bearish: DivergenceLine | None
    bullish: DivergenceLine | None


@dataclass(frozen=True)
class RsiIndicator:
    """RSI(14): its series aligned with the closes, the latest value, the
    swing pivots and the divergence lines at the series' end."""

    series: list[float | None]
    latest: float | None
    pivots: RsiPivots
    divergence: Divergences


def rsi_indicator(
    closes: Sequence[float], dates: Sequence[datetime.date] | None = None
) -> RsiIndicator:
    """The RSI of a series (dated, when `dates` is given, aligned with it)."""
    series = rsi_series(closes)
    latest = next((v for v in reversed(series) if v is not None), None)
    highs, lows = rsi_pivots(series, closes, dates=dates)
    return RsiIndicator(
        series=series,
        latest=latest,
        pivots=RsiPivots(highs, lows),
        divergence=Divergences(divergence_line(highs, True), divergence_line(lows, False)),
    )


@dataclass(frozen=True)
class RsiReading:
    latest: float | None
    bearish: DivergenceStrength | None
    bullish: DivergenceStrength | None


def rsi_reading(closes: Sequence[float]) -> RsiReading:
    """The latest RSI and the bearish/bullish divergence at the series' end."""
    rsi = rsi_indicator(closes)
    bearish, bullish = rsi.divergence.bearish, rsi.divergence.bullish
    return RsiReading(
        latest=rsi.latest,
        bearish=bearish.strength if bearish else None,
        bullish=bullish.strength if bullish else None,
    )


# --- Momentum Score ----------------------------------------------------------

#: Trading-day windows and weights of the 1M/3M/6M/1Y returns.
MOMENTUM_WINDOWS = {"r1m": 21, "r3m": 63, "r6m": 126, "r1y": 252}
MOMENTUM_WEIGHTS = {"r1m": 0.35, "r3m": 0.30, "r6m": 0.20, "r1y": 0.15}


@dataclass(frozen=True)
class MomentumScore:
    """0.35·r1M + 0.30·r3M + 0.20·r6M + 0.15·r1Y, the returns as fractions
    over the last 21/63/126/252 trading days of adjusted closes. Each return
    is None when its window isn't covered; the score needs all four."""

    r1m: float | None
    r3m: float | None
    r6m: float | None
    r1y: float | None
    score: float | None


def momentum(adj_closes: Sequence[float | None]) -> MomentumScore:
    """The Momentum Score of trading-day-indexed adjusted closes (oldest
    first): rN = adj[last] / adj[last - N] - 1, None when that point is
    missing, None or zero."""
    last = len(adj_closes) - 1
    latest = adj_closes[last] if last >= 0 else None

    def ret(n: int) -> float | None:
        if latest is None or last - n < 0:
            return None
        past = adj_closes[last - n]
        if past is None or past == 0:
            return None
        return latest / past - 1

    r1m, r3m, r6m, r1y = (ret(MOMENTUM_WINDOWS[k]) for k in ("r1m", "r3m", "r6m", "r1y"))
    score = (
        None
        if r1m is None or r3m is None or r6m is None or r1y is None
        else MOMENTUM_WEIGHTS["r1m"] * r1m
        + MOMENTUM_WEIGHTS["r3m"] * r3m
        + MOMENTUM_WEIGHTS["r6m"] * r6m
        + MOMENTUM_WEIGHTS["r1y"] * r1y
    )
    return MomentumScore(r1m, r3m, r6m, r1y, score)


# --- Clean Momentum ----------------------------------------------------------


@dataclass(frozen=True)
class CleanFit:
    """One window of Clean Momentum, the least-squares line through the log
    of its adjusted closes: `trend`, what the line gained over the window
    (exp(slope x sessions) - 1, a fraction), and `r2`, how closely the closes
    follow it (0 to 1). Both None without a fit; a flat window has a trend of
    0 and no `r2`."""

    trend: float | None
    r2: float | None


_NO_FIT = CleanFit(None, None)


@dataclass(frozen=True)
class CleanMomentum:
    """The Momentum Score's windows and weights on each window's fitted
    trend times its R² instead of its return, so a steady climb scores above
    a sudden jump. A fraction, but a ranking score, not a return. A flat
    window counts 0; the score needs all four fits."""

    fit1m: CleanFit
    fit3m: CleanFit
    fit6m: CleanFit
    fit1y: CleanFit
    score: float | None


def _clean_fit(adj_closes: Sequence[float | None], sessions: int) -> CleanFit:
    """The fit of the last `sessions` adjusted closes: none when there are
    too few, or any is missing or not positive. A flat window (all its
    closes equal, or too close to tell apart) has no trend, and no R²."""
    if len(adj_closes) < sessions:
        return _NO_FIT
    window = adj_closes[-sessions:]
    logs: list[float] = []
    flat = True
    for close in window:
        if close is None or not close > 0:
            return _NO_FIT
        if close != window[0]:
            flat = False
        logs.append(math.log(close))
    if flat:
        return CleanFit(0.0, None)

    mean_y = _plain_sum(logs) / sessions
    mean_x = (sessions - 1) / 2
    num = 0.0
    den_x = 0.0
    ss_tot = 0.0
    for i in range(sessions):
        dx = i - mean_x
        dy = logs[i] - mean_y
        num += dx * dy
        den_x += dx * dx
        ss_tot += dy * dy
    if ss_tot == 0:
        return CleanFit(0.0, None)
    return CleanFit(math.exp((num / den_x) * sessions) - 1, (num * num) / (den_x * ss_tot))


def clean_momentum(adj_closes: Sequence[float | None]) -> CleanMomentum:
    """Clean Momentum of trading-day-indexed adjusted closes (oldest first).
    Equal to the Momentum Score on a perfectly steady series."""
    fits = [_clean_fit(adj_closes, MOMENTUM_WINDOWS[k]) for k in ("r1m", "r3m", "r6m", "r1y")]
    c1m, c3m, c6m, c1y = (None if f.trend is None else f.trend * (f.r2 or 0.0) for f in fits)
    score = (
        None
        if c1m is None or c3m is None or c6m is None or c1y is None
        else MOMENTUM_WEIGHTS["r1m"] * c1m
        + MOMENTUM_WEIGHTS["r3m"] * c3m
        + MOMENTUM_WEIGHTS["r6m"] * c6m
        + MOMENTUM_WEIGHTS["r1y"] * c1y
    )
    return CleanMomentum(*fits, score)
