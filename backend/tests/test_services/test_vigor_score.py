"""Vigor's absolute normalisation: fixed bounds, clamping, missing metrics
dropping out and the remaining weights renormalising."""

import pytest

from asistrader.services.vigor import BOUNDS, WEIGHTS, Bounds, normalize, score_metrics, vigor_of_closes
from asistrader.services.vigor.indicators import TechnicalMetrics
from asistrader.services.vigor.score import vigor_metrics

UNIT: dict = {key: Bounds(0.0, 1.0) for key in WEIGHTS}


def test_the_weights_are_screenings_technical_weights() -> None:
    assert dict(WEIGHTS) == {
        "trend_rate": 0.30,
        "bullish": 0.25,
        "divergence": 0.20,
        "rsi_band": 0.15,
        "change": 0.10,
    }


def test_every_bound_rises() -> None:
    assert set(BOUNDS) == set(WEIGHTS)
    assert all(b.high > b.low for b in BOUNDS.values())


@pytest.mark.parametrize(
    ("value", "expected"),
    [(-2.0, 0.0), (2.0, 0.5), (4.0, 0.75), (6.0, 1.0), (-100.0, 0.0), (100.0, 1.0)],
)
def test_normalize_maps_linearly_between_the_bounds_and_clamps_outside(value: float, expected: float) -> None:
    assert normalize(value, Bounds(-2.0, 6.0)) == pytest.approx(expected)


def test_normalize_refuses_bounds_that_dont_rise() -> None:
    with pytest.raises(ValueError):
        normalize(1.0, Bounds(1.0, 1.0))


def test_all_metrics_present_is_the_weighted_mean_times_100() -> None:
    values = {"trend_rate": 1.0, "bullish": 0.5, "divergence": 0.0, "rsi_band": 1.0, "change": 0.5}
    vigor = score_metrics(values, UNIT)
    assert vigor.score == pytest.approx(100 * (0.30 + 0.125 + 0.0 + 0.15 + 0.05))
    assert [m.key for m in vigor.metrics] == list(WEIGHTS)
    assert sum(m.contribution for m in vigor.metrics) == pytest.approx(vigor.score)


def test_values_beyond_the_bounds_score_as_the_bound() -> None:
    inside = score_metrics({k: 1.0 for k in WEIGHTS}, UNIT)
    beyond = score_metrics({k: 50.0 for k in WEIGHTS}, UNIT)
    below = score_metrics({k: -50.0 for k in WEIGHTS}, UNIT)
    assert inside.score == beyond.score == pytest.approx(100)
    assert below.score == 0


def test_a_missing_metric_drops_out_and_the_others_renormalise() -> None:
    values = {"trend_rate": 1.0, "bullish": 0.0, "divergence": None, "rsi_band": None, "change": None}
    vigor = score_metrics(values, UNIT)
    # Only trend (0.30, scoring 1) and bullish (0.25, scoring 0) count.
    assert vigor.score == pytest.approx(100 * 0.30 / 0.55)
    by_key = {m.key: m for m in vigor.metrics}
    assert by_key["divergence"].value is None
    assert by_key["divergence"].normalized is None
    assert by_key["divergence"].contribution is None
    assert by_key["divergence"].weight == 0.20
    assert by_key["trend_rate"].contribution == pytest.approx(100 * 0.30 / 0.55)


def test_no_metric_means_no_vigor() -> None:
    vigor = score_metrics({k: None for k in WEIGHTS}, UNIT)
    assert vigor.score is None
    assert all(m.contribution is None for m in vigor.metrics)
    assert len(vigor.metrics) == len(WEIGHTS)


@pytest.mark.parametrize(("divergence", "expected"), [(-3, 0.0), (-2, 1 / 6), (0, 0.5), (2, 5 / 6), (3, 1.0)])
def test_every_divergence_strength_scores_apart(divergence: int, expected: float) -> None:
    assert normalize(divergence, BOUNDS["divergence"]) == pytest.approx(expected)


def test_divergence_counts_only_with_an_rsi() -> None:
    no_rsi = TechnicalMetrics(None, None, 0, None, None, 0.01)
    with_rsi = TechnicalMetrics(None, None, 0, 0.0, 50.0, 0.01)
    assert vigor_metrics(no_rsi)["divergence"] is None
    assert vigor_metrics(with_rsi)["divergence"] == 0.0


def test_a_steady_uptrend_scores_higher_than_a_steady_downtrend() -> None:
    up = [100 * 1.002**i for i in range(275)]
    down = [100 * 0.998**i for i in range(275)]
    assert vigor_of_closes(up).score > vigor_of_closes(down).score


def test_too_few_closes_for_any_metric_has_no_vigor() -> None:
    assert vigor_of_closes([]).score is None
    assert vigor_of_closes([100.0]).score is None
