"""Clean Momentum in the engine (#175): the worked examples and its edge
cases. The parity fixture holds it to the Radar's on whole cards."""

import math

import pytest

from asistrader.simulation.engine.indicators import (
    CleanFit,
    clean_momentum,
    momentum,
    sma_structure,
)

FLAT = [100.0] * 253
JUMP = [100.0] * 238 + [122.0] * 15
NO_FIT = CleanFit(None, None)


def steady(drift: float, n: int = 253) -> list[float]:
    return [100 * math.exp(drift * i) for i in range(n)]


@pytest.mark.parametrize(
    ("closes", "score", "clean", "bullish"),
    [
        (steady(0.001), 0.0967816, 0.0967816, 10),
        (steady(-0.001), -0.0826806, -0.0826806, 0),
        (JUMP, 0.22, 0.1089651, 9),
        (FLAT, 0, 0, 0),
    ],
    ids=["steady climb", "steady decline", "flat, then a one-day jump", "flat"],
)
def test_the_worked_examples(closes: list[float], score: float, clean: float, bullish: int) -> None:
    assert momentum(closes).score == pytest.approx(score, abs=1e-6)
    assert clean_momentum(closes).score == pytest.approx(clean, abs=1e-6)
    assert sma_structure(closes).bullish_score == bullish


def test_each_window_has_its_trend_and_fit() -> None:
    clean = clean_momentum(steady(0.001))
    assert clean.fit1m.trend == pytest.approx(math.exp(0.021) - 1)
    assert clean.fit1y.trend == pytest.approx(math.exp(0.252) - 1)
    assert clean.fit1y.r2 == pytest.approx(1)
    assert clean_momentum(JUMP).fit1y.r2 == pytest.approx(0.16794, abs=1e-5)


def test_a_flat_window_has_no_trend_and_no_fit() -> None:
    assert clean_momentum(FLAT).fit1m == CleanFit(0.0, None)


def test_closes_too_flat_to_tell_apart_never_divide_by_zero() -> None:
    # Two adjacent floats with the same logarithm: not equal, but no variance.
    big = 1e15
    nearly = [big if i % 2 else math.nextafter(big, math.inf) for i in range(253)]
    assert len(set(nearly)) == 2 and len({math.log(c) for c in nearly}) == 1

    clean = clean_momentum(nearly)

    assert clean.fit1y.trend == pytest.approx(0, abs=1e-9)
    assert clean.score == pytest.approx(0, abs=1e-9)


def test_the_score_needs_all_four_windows() -> None:
    short = clean_momentum(steady(0.001, 251))
    assert short.fit6m.trend is not None
    assert short.fit1y == NO_FIT
    assert short.score is None
    assert clean_momentum([]).fit1m == NO_FIT


@pytest.mark.parametrize("bad", [None, 0.0, -5.0, math.nan])
def test_a_missing_or_non_positive_adjusted_close_leaves_no_score(bad: float | None) -> None:
    closes: list[float | None] = list(steady(0.001))
    closes[120] = bad  # Inside the year only.
    clean = clean_momentum(closes)
    assert clean.fit6m.trend is not None
    assert clean.fit1y == NO_FIT
    assert clean.score is None
