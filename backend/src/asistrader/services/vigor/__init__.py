"""Vigor (GLOSSARY): an absolute 0–100 score of a price series' technical
picture, computed here from bars so the same code can later compute its
daily history (ADR 0006).

  * `indicators` — Screening's technical metrics, from the Radar's indicators
    (ported in `asistrader.simulation.engine.indicators`), checked against the
    frontend on a shared fixture.
  * `score` — the metrics, their fixed bounds and weights, and the score.
  * `service` — Vigor of instruments and Benchmarks (closes through the Bars
    port), Basket Indexes and Portfolio Performance Indexes, on one window.
  * `history` — the daily Vigor history of every series, kept as a stored
    view, and its ranking within a scope (BCR, TTRR). Imported as
    `asistrader.services.vigor.history`.
"""

from asistrader.services.vigor.score import (
    BOUNDS,
    WEIGHTS,
    Bounds,
    MetricKey,
    MetricScore,
    Vigor,
    normalize,
    score_metrics,
    vigor_of_closes,
)
from asistrader.services.vigor.service import (
    VIGOR_WINDOW_DAYS,
    SeriesVigor,
    basket_vigor,
    instrument_vigor,
    portfolio_vigor,
    series_vigor,
)

__all__ = [
    "BOUNDS",
    "WEIGHTS",
    "Bounds",
    "MetricKey",
    "MetricScore",
    "Vigor",
    "normalize",
    "score_metrics",
    "vigor_of_closes",
    "VIGOR_WINDOW_DAYS",
    "SeriesVigor",
    "basket_vigor",
    "instrument_vigor",
    "portfolio_vigor",
    "series_vigor",
]
