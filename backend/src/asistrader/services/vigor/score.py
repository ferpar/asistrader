"""Vigor: an absolute 0–100 score of a close series' technical picture.

The five metrics of Screening's technical family, with its weights, but
normalised **absolutely** (ADR 0006): each metric maps to 0–1 through fixed
bounds and is clamped outside them, so a given Vigor means the same in every
table and on every day, whatever else is being scored. A missing metric
drops out and the other weights renormalise; the result is ×100.

Screening keeps its own relative normalisation (min-max across the rated
set); only the metric definitions are shared.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from asistrader.services.vigor.indicators import TechnicalMetrics, technical_metrics

MetricKey = Literal["trend_rate", "bullish", "divergence", "rsi_band", "change"]

#: Screening's technical weights (`DEFAULT_WEIGHTS.technical` in
#: `frontend/src/domain/screening/screeningScore.ts`), in display order. New
#: weights, like new bounds, must be regenerated into the Vigor parity
#: fixture (`frontend/scripts/generateVigorParity.ts`), which other apps copy.
WEIGHTS: Mapping[MetricKey, float] = {
    "trend_rate": 0.30,  # mean annualised LR20/50/200 slope
    "bullish": 0.25,  # SMA structure, bullish pairs out of 10
    "divergence": 0.20,  # signed RSI divergence strength, -3..3
    "rsi_band": 0.15,  # RSI band, oversold favoured
    "change": 0.10,  # mean of the 5-day and 50-day average daily change
}


@dataclass(frozen=True)
class Bounds:
    """A metric's value at 0 and at 1; values outside are clamped."""

    low: float
    high: float


#: Fixed normalisation bounds, one per metric.
#:
#: Calibrated on 2026-12-18 by
#: `python -m asistrader.cli.calibrate_vigor --as-of 2026-11-24 --samples 12`:
#: the 5th–95th percentile of the metrics of the 87 instruments in the
#: `tickers` table of the dev database (Yahoo-mode bars, 2024-01-02 to
#: 2026-11-24), pooled over 12 days 30 days apart (2025-12-29 to 2026-11-24)
#: so one regime doesn't set the scale. RSI band, 0 for most instruments, is
#: symmetric at ±the 95th percentile of its non-zero magnitudes; divergence
#: spans its full -3..3 range, so a strong divergence scores apart from a
#: moderate one (the script's docstring says why). Recalibrate only
#: deliberately, on the production universe: a new bound changes the meaning
#: of every Vigor shown or stored (ADR 0006), and the final Vigor recorded in
#: the Vigor parity fixture, which other apps copy, must be regenerated
#: (`frontend/scripts/generateVigorParity.ts`).
BOUNDS: Mapping[MetricKey, Bounds] = {
    "trend_rate": Bounds(-1.8597939175680451, 2.6795509497928367),
    "bullish": Bounds(0.0, 10.0),
    "divergence": Bounds(-3.0, 3.0),
    "rsi_band": Bounds(-11.757311689741691, 11.757311689741691),
    "change": Bounds(-0.009155565186347843, 0.009630795223962917),
}


def normalize(value: float, bounds: Bounds) -> float:
    """`value` mapped linearly onto 0–1 between the bounds, clamped."""
    if bounds.high <= bounds.low:
        raise ValueError(f"bounds must rise: {bounds}")
    t = (value - bounds.low) / (bounds.high - bounds.low)
    return min(1.0, max(0.0, t))


@dataclass(frozen=True)
class MetricScore:
    """One metric's part in a Vigor.

    `value` is the raw metric (None when it can't be computed), `normalized`
    its 0–1 score, `weight` its nominal weight and `contribution` the points
    of the 0–100 Vigor it adds once the weights of the present metrics are
    renormalised (the contributions sum to the Vigor).
    """

    key: MetricKey
    value: float | None
    normalized: float | None
    weight: float
    contribution: float | None


@dataclass(frozen=True)
class Vigor:
    """A Vigor and its per-metric breakdown; `score` is None when no metric
    can be computed."""

    score: float | None
    metrics: tuple[MetricScore, ...]


def vigor_metrics(metrics: TechnicalMetrics) -> dict[MetricKey, float | None]:
    """The five raw Vigor metrics from Screening's technical metrics.

    Divergence counts only when the series has an RSI: without one there are
    no pivots, and Screening's 0 would read as "no divergence" rather than
    "can't tell".
    """
    return {
        "trend_rate": metrics.avg_annualized_tir,
        "bullish": None if metrics.bullish_score is None else float(metrics.bullish_score),
        "divergence": None if metrics.rsi_latest is None else float(metrics.divergence),
        "rsi_band": metrics.rsi_band,
        "change": metrics.momentum,
    }


def score_metrics(
    values: Mapping[MetricKey, float | None],
    bounds: Mapping[MetricKey, Bounds] | None = None,
    weights: Mapping[MetricKey, float] | None = None,
) -> Vigor:
    """Vigor from raw metric values: each normalised through its bounds,
    weighted over the metrics present, ×100. Bounds and weights default to
    the module's `BOUNDS` and `WEIGHTS`, read on each call."""
    bounds = BOUNDS if bounds is None else bounds
    weights = WEIGHTS if weights is None else weights
    normalized = {
        key: None if values.get(key) is None else normalize(values[key], bounds[key])  # type: ignore[arg-type]
        for key in weights
    }
    present = sum(w for key, w in weights.items() if normalized[key] is not None)
    if present == 0:
        return Vigor(
            score=None,
            metrics=tuple(MetricScore(k, None, None, w, None) for k, w in weights.items()),
        )
    parts = tuple(
        MetricScore(
            key=key,
            value=values.get(key),
            normalized=normalized[key],
            weight=w,
            contribution=None if normalized[key] is None else 100 * w * normalized[key] / present,  # type: ignore[operator]
        )
        for key, w in weights.items()
    )
    return Vigor(score=sum(p.contribution or 0.0 for p in parts), metrics=parts)


def vigor_of_closes(closes: Sequence[float]) -> Vigor:
    """Vigor of a close series, oldest first."""
    return score_metrics(vigor_metrics(technical_metrics(closes)))
