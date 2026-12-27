"""Screening's technical metrics, the ones Vigor scores.

A port of the technical metrics of
`frontend/src/domain/screening/screeningScore.ts`, computed from the Radar's
indicators. Those live in the simulation engine
(`asistrader.simulation.engine.indicators`), which computes the Radar's cards
from the same port; Vigor depends on the engine, never the reverse (ADR 0011).
Both are checked against the frontend on a shared fixture
(`frontend/src/domain/vigor/__fixtures__/vigorParity.json`). The backend
holds them within 1e-9; the frontend's parity test requires the five metrics
Vigor scores to be **bit-identical** to the TypeScript's on the fixture's
cases (the final Vigor recorded there is scored from these), so keep the
port's arithmetic in the TypeScript's order.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from asistrader.simulation.engine.indicators import (
    RSI_OVERBOUGHT,
    RSI_OVERSOLD,
    RsiReading,
    annualized_tir,
    avg_change_pct,
    bullish_score,
    regression_slope_pct,
    rsi_reading,
)


def _mean(values: Sequence[float]) -> float:
    # A plain left-to-right sum, as in the TypeScript (see the engine's
    # indicators on Python's compensated `sum()`).
    total = 0.0
    for v in values:
        total += v
    return total / len(values)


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
