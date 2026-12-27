"""The Vigor port agrees with the frontend's radar on the shared fixture.

`frontend/src/domain/vigor/__fixtures__/vigorParity.json` holds close series
and what the TypeScript indicators compute from them (written by
`frontend/scripts/generateVigorParity.ts`; the frontend checks it too).
Every indicator the port reimplements must match within a tight tolerance.

Each case also records its final Vigor, scored by `vigor_of_closes` when the
fixture was generated, and the bounds version it was scored under: Vigor must
still score it within the same tolerance, under the same version. Other apps
copy the fixture to check their own Vigor against AsisTrader's, so a new
formula, bounds or weights must be regenerated into it.
"""

import json
from pathlib import Path

import pytest

from asistrader.services.vigor import indicators as screening
from asistrader.services.vigor import vigor_of_closes
from asistrader.services.vigor.history import bounds_version
from asistrader.simulation.engine import indicators as ind

FIXTURE = (
    Path(__file__).resolve().parents[3]
    / "frontend/src/domain/vigor/__fixtures__/vigorParity.json"
)
CASES = json.loads(FIXTURE.read_text())["cases"]

TOLERANCE = 1e-9


def close_to(actual: float | None, expected: float | None) -> bool:
    if actual is None or expected is None:
        return actual is expected
    return actual == pytest.approx(expected, rel=TOLERANCE, abs=TOLERANCE)


@pytest.fixture(params=CASES, ids=[c["name"] for c in CASES])
def case(request: pytest.FixtureRequest) -> dict:
    return request.param


def test_the_fixture_covers_every_divergence_strength() -> None:
    seen = {
        f"{side}:{c['expected']['divergence'][side]}"
        for c in CASES
        for side in ("bearish", "bullish")
        if c["expected"]["divergence"][side]
    }
    assert seen == {f"{s}:{k}" for s in ("bearish", "bullish") for k in ("weak", "moderate", "strong")}


def test_moving_averages_and_sma_structure(case: dict) -> None:
    closes, expected = case["closes"], case["expected"]
    for period in (5, 20, 50, 200):
        assert close_to(ind.sma(closes, period), expected["sma"][f"sma{period}"]), period
    assert ind.bullish_score(closes) == expected["bullishScore"]


def test_average_daily_changes(case: dict) -> None:
    closes, expected = case["closes"], case["expected"]
    assert close_to(ind.avg_change_pct(closes, 5), expected["avgChangePct5d"])
    assert close_to(ind.avg_change_pct(closes, 50), expected["avgChangePct50d"])


def test_regression_slopes_and_trend_rates(case: dict) -> None:
    closes, expected = case["closes"], case["expected"]
    for period in (20, 50, 200):
        slope = ind.regression_slope_pct(closes, period)
        assert close_to(slope, expected["slopePct"][f"lr{period}"]), period
        assert close_to(ind.annualized_tir(slope), expected["annualizedTir"][f"lr{period}"]), period


def test_rsi_series_pivots_and_divergence(case: dict) -> None:
    closes, expected = case["closes"], case["expected"]
    series = ind.rsi_series(closes)
    assert len(series) == len(expected["rsiSeries"])
    assert all(close_to(a, e) for a, e in zip(series, expected["rsiSeries"]))
    highs, lows = ind.rsi_pivots(series, closes)
    assert [p.index for p in highs] == expected["pivots"]["highs"]
    assert [p.index for p in lows] == expected["pivots"]["lows"]
    reading = ind.rsi_reading(closes)
    assert close_to(reading.latest, expected["rsiLatest"])
    assert reading.bearish == expected["divergence"]["bearish"]
    assert reading.bullish == expected["divergence"]["bullish"]


def test_screenings_technical_metrics(case: dict) -> None:
    metrics = screening.technical_metrics(case["closes"])
    expected = case["expected"]["technical"]
    assert close_to(metrics.avg_annualized_tir, expected["avgAnnualizedTir"])
    assert metrics.bullish_score == expected["bullishScore"]
    assert metrics.divergence == expected["divergence"]
    assert close_to(metrics.rsi_band, expected["rsiBand"])
    assert close_to(metrics.rsi_latest, expected["rsiLatest"])
    assert close_to(metrics.momentum, expected["momentum"])


def test_the_fixture_is_scored_under_the_current_bounds_version() -> None:
    # A new bounds version (bounds, weights, window or formula) means the
    # recorded Vigor no longer says what it was computed under: regenerate it.
    assert {c["vigor"]["bounds_version"] for c in CASES} == {bounds_version()}


def test_final_vigor_and_its_components(case: dict) -> None:
    vigor = vigor_of_closes(case["closes"])
    expected = case["vigor"]
    assert close_to(vigor.score, expected["score"])
    assert [m.key for m in vigor.metrics] == [m["key"] for m in expected["metrics"]]
    for actual, recorded in zip(vigor.metrics, expected["metrics"]):
        for field in ("value", "normalized", "weight", "contribution"):
            assert close_to(getattr(actual, field), recorded[field]), (actual.key, field)
