"""`asistrader.cli.calibrate_vigor`: proposes Vigor's bounds from the tickers'
metrics, read through the Bars port."""

from collections.abc import Iterator
from dataclasses import replace
from datetime import date, timedelta

import pytest
from sqlalchemy.orm import Session

from asistrader.cli.calibrate_vigor import calibrate, calibrate_metric, main, percentiles, sample_days
from asistrader.market_data import wiring
from asistrader.market_data.bars import Bar
from asistrader.market_data.bars.fake import FakeBars
from asistrader.models.db import Ticker
from asistrader.services.vigor import WEIGHTS, Bounds

AS_OF = date(2026, 11, 24)


@pytest.fixture
def bars() -> Iterator[FakeBars]:
    fake = FakeBars()
    previous = wiring.install(replace(wiring.current(), bars=wiring.shared(fake)))
    yield fake
    wiring.install(previous)


def give(bars: FakeBars, symbol: str, daily: float, n: int = 300) -> None:
    first = AS_OF - timedelta(days=n - 1)
    bars.add_bars(
        symbol,
        [Bar(first + timedelta(days=i), *(4 * [100 * daily**i]), 100 * daily**i, 1.0) for i in range(n)],
    )


def test_percentiles_interpolate_linearly() -> None:
    assert percentiles(list(range(101))) == pytest.approx((5.0, 95.0))
    assert percentiles([3.0]) == (3.0, 3.0)


def test_a_plain_metric_proposes_its_p5_to_p95() -> None:
    row = calibrate_metric("trend_rate", [float(v) for v in range(101)])
    assert row.proposed == Bounds(pytest.approx(5.0), pytest.approx(95.0))


def test_a_zero_neutral_metric_is_symmetric_from_its_non_zero_magnitudes() -> None:
    # 90% in the RSI band: p5–p95 alone would collapse to a step around 0.
    values = [0.0] * 90 + [-float(v) for v in range(1, 6)] + [float(v) for v in range(1, 6)]
    row = calibrate_metric("rsi_band", values)
    half = percentiles([float(v) for v in [*range(1, 6), *range(1, 6)]])[1]
    assert row.proposed == Bounds(-half, half)


def test_a_zero_neutral_metric_always_zero_falls_back_to_its_natural_range() -> None:
    assert calibrate_metric("rsi_band", [0.0] * 10).proposed == Bounds(-30.0, 30.0)


def test_divergence_always_spans_its_full_range() -> None:
    # Strong divergences are rare: p95 of the magnitudes alone would be 2.
    values = [0.0] * 50 + [1.0] * 30 + [-2.0] * 15 + [3.0] * 2
    assert calibrate_metric("divergence", values).proposed == Bounds(-3.0, 3.0)


def test_no_values_proposes_nothing() -> None:
    assert calibrate_metric("change", []).proposed is None


def test_sample_days_end_on_the_day_given() -> None:
    assert sample_days(AS_OF, 3, 30) == [AS_OF, AS_OF - timedelta(days=30), AS_OF - timedelta(days=60)]


def test_calibrates_every_ticker_pooling_the_days(db_session: Session, bars: FakeBars) -> None:
    db_session.add_all([Ticker(symbol="UP"), Ticker(symbol="DOWN")])
    db_session.commit()
    give(bars, "UP", 1.002)
    give(bars, "DOWN", 0.998)
    rows = calibrate(db_session, days=sample_days(AS_OF, 2, 10))
    assert [r.key for r in rows] == list(WEIGHTS)
    assert all(r.count == 4 for r in rows)  # 2 tickers × 2 days


def test_main_prints_a_bounds_block(db_session: Session, bars: FakeBars, capsys: pytest.CaptureFixture[str]) -> None:
    give(bars, "UP", 1.002)
    give(bars, "DOWN", 0.998)
    assert main(["UP", "DOWN", "--as-of", AS_OF.isoformat()], session=db_session) == 0
    out = capsys.readouterr().out
    assert "BOUNDS: Mapping[MetricKey, Bounds] = {" in out
    for key in WEIGHTS:
        assert f'"{key}": Bounds(' in out
