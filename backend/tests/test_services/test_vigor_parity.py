"""The Vigor port agrees with the frontend's radar on the shared fixture.

`frontend/src/domain/vigor/__fixtures__/vigorParity.json` holds close series
and what the TypeScript indicators compute from them (written by
`frontend/scripts/generateVigorParity.ts`; the frontend checks it too).
Every indicator the port reimplements must match within a tight tolerance.

It also records Vigor's definition (`vigor_definition`: weights, bounds,
window, formula and bounds version, rules in words) and each case's final
Vigor, scored by `vigor_of_closes` when the fixture was generated: the
definition must still be Vigor's, and Vigor must still score each case within
the same tolerance. Other apps copy the fixture to check their own Vigor
against AsisTrader's, so a new formula, weights, bounds or window must be
regenerated into it.
"""

import hashlib
import json
from pathlib import Path

import pytest

from asistrader.cli import vigor_parity
from asistrader.services.vigor import BOUNDS, VIGOR_WINDOW_DAYS, WEIGHTS, vigor_of_closes
from asistrader.services.vigor import indicators as screening
from asistrader.services.vigor.history import FORMULA_VERSION, bounds_version
from asistrader.simulation.engine import indicators as ind

FIXTURE = (
    Path(__file__).resolve().parents[3]
    / "frontend/src/domain/vigor/__fixtures__/vigorParity.json"
)
DATA = json.loads(FIXTURE.read_text())
CASES = DATA["cases"]
DEFINITION = DATA["vigor_definition"]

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


def test_the_fixture_records_vigors_definition() -> None:
    # A new formula, weights, bounds or window means the recorded Vigor no
    # longer says what it was computed under: regenerate the fixture.
    assert DEFINITION["metrics"] == list(WEIGHTS)
    assert DEFINITION["weights"] == dict(WEIGHTS)
    assert DEFINITION["bounds"] == {k: {"low": b.low, "high": b.high} for k, b in BOUNDS.items()}
    assert DEFINITION["window_days"] == VIGOR_WINDOW_DAYS
    assert DEFINITION["formula_version"] == FORMULA_VERSION
    assert DEFINITION["bounds_version"] == bounds_version()
    digest = hashlib.sha256(DEFINITION["bounds_version_input"].encode()).hexdigest()
    assert digest[:16] == DEFINITION["bounds_version"]
    # And the rest, the rules in words included, as the CLI writes it now.
    assert DEFINITION == vigor_parity.definition()


def test_the_fixture_is_scored_under_the_current_bounds_version() -> None:
    assert {c["vigor"]["bounds_version"] for c in CASES} == {bounds_version()}


def test_the_fixture_pins_every_bound() -> None:
    # Two distinct values strictly inside a metric's bounds fix both of them;
    # values only at 0 or clamped would pass under other bounds too.
    inside: dict[str, set[float]] = {key: set() for key in WEIGHTS}
    for c in CASES:
        for m in c["vigor"]["metrics"]:
            if m["normalized"] is not None and 0 < m["normalized"] < 1:
                inside[m["key"]].add(m["normalized"])
    assert {key for key, values in inside.items() if len(values) < 2} == set()


def test_final_vigor_and_its_components(case: dict) -> None:
    vigor = vigor_of_closes(case["closes"])
    expected = case["vigor"]
    assert close_to(vigor.score, expected["score"])
    assert [m.key for m in vigor.metrics] == [m["key"] for m in expected["metrics"]]
    for actual, recorded in zip(vigor.metrics, expected["metrics"]):
        for field in ("value", "normalized", "weight", "contribution"):
            assert close_to(getattr(actual, field), recorded[field]), (actual.key, field)
