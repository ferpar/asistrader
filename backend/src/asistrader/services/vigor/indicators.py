"""The technical indicators Vigor needs, ported from the frontend's radar.

A line-for-line port of `frontend/src/domain/radar/indicators.ts` (SMA
structure, average price changes, linear regression, Wilder RSI, RSI pivots
and divergence) and of the technical metrics of
`frontend/src/domain/screening/screeningScore.ts`. The two are kept in step by
a shared fixture (`frontend/src/domain/vigor/__fixtures__/vigorParity.json`)
that both test suites check: change one side and the other's parity test
fails until the fixture is regenerated and the other side follows.

Sums are plain left-to-right loops, as in the TypeScript: Python's `sum()`
compensates floating-point error since 3.12, which would drift from the
frontend in the last bits.

Every function takes closes oldest first and returns None where the
TypeScript returns null.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

# --- Moving averages and changes --------------------------------------------


def _plain_sum(values: Sequence[float]) -> float:
    total = 0.0
    for v in values:
        total += v
    return total


def _mean(values: Sequence[float]) -> float:
    return _plain_sum(values) / len(values)


def sma(closes: Sequence[float], period: int) -> float | None:
    """Simple moving average of the last `period` closes."""
    if len(closes) < period:
        return None
    return _plain_sum(closes[-period:]) / period


def bullish_score(closes: Sequence[float]) -> int | None:
    """SMA structure: how many of the 10 pairs of (price, SMA5, SMA20, SMA50,
    SMA200), taken shortest to longest, are in bullish order (the shorter
    above the longer). None without 200 closes."""
    if not closes:
        return None
    averages = [sma(closes, 5), sma(closes, 20), sma(closes, 50), sma(closes, 200)]
    if any(a is None for a in averages):
        return None
    ordered = [closes[-1], *averages]
    score = 0
    for i in range(len(ordered)):
        for j in range(i + 1, len(ordered)):
            if ordered[i] > ordered[j]:  # type: ignore[operator]
                score += 1
    return score


def avg_change_pct(closes: Sequence[float], n: int) -> float | None:
    """Mean daily fractional change over the last `n` changes (fewer when
    the series is shorter), skipping a change from a zero close."""
    if len(closes) < 2:
        return None
    window = closes[max(0, len(closes) - n - 1) :]
    if len(window) < 2:
        return None
    total = 0.0
    count = 0
    for i in range(1, len(window)):
        prev = window[i - 1]
        if prev == 0:
            continue
        total += (window[i] - prev) / prev
        count += 1
    return total / count if count else None


# --- Linear regression -------------------------------------------------------


def regression_slope_pct(closes: Sequence[float], period: int) -> float | None:
    """Slope of the least-squares line through the last `period` closes, per
    bar, as a fraction of their mean."""
    if period < 2 or len(closes) < period:
        return None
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
        return None
    slope = num / den_x
    return None if mean_y == 0 else slope / mean_y


TIR_ANNUALIZATION_DAYS = 365


def annualized_tir(slope_pct: float | None) -> float | None:
    """A per-bar slope fraction scaled to a year (the Trend Rate's unit)."""
    return None if slope_pct is None else slope_pct * TIR_ANNUALIZATION_DAYS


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
    index: int
    rsi: float
    price: float


def rsi_pivots(
    series: Sequence[float | None], closes: Sequence[float], w: int = RSI_PIVOT_WIDTH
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
        pivot = RsiPivot(index=i, rsi=v, price=extreme)
        (highs if is_high else lows).append(pivot)
    return highs, lows


DivergenceStrength = Literal["weak", "moderate", "strong"]


def divergence_strength(
    pivots: Sequence[RsiPivot], is_high: bool, touch_tol: float = RSI_TOUCH_TOLERANCE
) -> DivergenceStrength | None:
    """The strength of the divergence ending at the latest pivot, or None.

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
    touching = 0
    for p in earlier:
        if p.index <= start.index or p.index >= pf.index:
            continue
        line_rsi = start.rsi + rsi_slope * (p.index - start.index)
        gap = line_rsi - p.rsi if is_high else p.rsi - line_rsi
        if -1e-6 <= gap <= touch_tol:
            touching += 1
    touch_count = touching + 2
    if touch_count >= 4:
        return "strong"
    return "moderate" if touch_count == 3 else "weak"


@dataclass(frozen=True)
class RsiReading:
    latest: float | None
    bearish: DivergenceStrength | None
    bullish: DivergenceStrength | None


def rsi_reading(closes: Sequence[float]) -> RsiReading:
    """The latest RSI and the bearish/bullish divergence at the series' end."""
    series = rsi_series(closes)
    latest = next((v for v in reversed(series) if v is not None), None)
    highs, lows = rsi_pivots(series, closes)
    return RsiReading(
        latest=latest,
        bearish=divergence_strength(highs, True),
        bullish=divergence_strength(lows, False),
    )


# --- Screening's technical metrics -------------------------------------------

_STRENGTH_SCALAR = {"weak": 1, "moderate": 2, "strong": 3}


def divergence_scalar(reading: RsiReading) -> int:
    """Signed strength: bullish positive, bearish negative, none 0."""
    bull = _STRENGTH_SCALAR[reading.bullish] if reading.bullish else 0
    bear = _STRENGTH_SCALAR[reading.bearish] if reading.bearish else 0
    return bull - bear


def rsi_band(rsi: float | None) -> float | None:
    """Oversold (<30) scores its depth, overbought (>70) minus its height,
    in-band 0."""
    if rsi is None:
        return None
    if rsi < RSI_OVERSOLD:
        return RSI_OVERSOLD - rsi
    if rsi > RSI_OVERBOUGHT:
        return -(rsi - RSI_OVERBOUGHT)
    return 0.0


@dataclass(frozen=True)
class TechnicalMetrics:
    """Screening's technical family, raw (before any normalisation).

    `divergence` is 0, not None, without pivots, as in Screening; Vigor
    drops it when the series is too short for an RSI.
    """

    avg_annualized_tir: float | None
    bullish_score: int | None
    divergence: int
    rsi_band: float | None
    rsi_latest: float | None
    momentum: float | None


def technical_metrics(closes: Sequence[float]) -> TechnicalMetrics:
    """The technical metrics of a close series (oldest first), as Screening
    computes them from the radar's indicator set."""
    tirs = [
        t
        for t in (annualized_tir(regression_slope_pct(closes, p)) for p in (20, 50, 200))
        if t is not None
    ]
    moms = [m for m in (avg_change_pct(closes, 5), avg_change_pct(closes, 50)) if m is not None]
    reading = rsi_reading(closes)
    return TechnicalMetrics(
        avg_annualized_tir=_mean(tirs) if tirs else None,
        bullish_score=bullish_score(closes),
        divergence=divergence_scalar(reading),
        rsi_band=rsi_band(reading.latest),
        rsi_latest=reading.latest,
        momentum=_mean(moms) if moms else None,
    )
