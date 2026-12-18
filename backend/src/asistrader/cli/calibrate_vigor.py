"""Calibrate Vigor's fixed normalisation bounds (ADR 0006).

Usage:
    python -m asistrader.cli.calibrate_vigor [--as-of YYYY-MM-DD]
        [--samples N] [--step-days D] [SYMBOL ...]

Computes the five raw Vigor metrics of every instrument in the `tickers`
table (or only the given symbols), through the configured Bars adapter, and
prints per metric the 5th and 95th percentile of their values, with a
proposed `BOUNDS` block for `asistrader/services/vigor/score.py`. It changes
nothing: copying the proposal into the code is the deliberate step, since a
new bound changes the meaning of every Vigor already shown or stored.

By default it reads each instrument's current values (on `--as-of`, default
today). `--samples N` pools N days instead, `--step-days` apart (default 30)
and ending on `--as-of`, so one market regime (a sell-off, a rally) doesn't
set the scale for every day.

The proposal is the p5–p95 range, except for a metric whose 0 is a neutral
reading that most instruments sit on (divergence: none; RSI band: inside
30–70). There p5–p95 measures how often the metric fires rather than how far
it goes, and collapses to a near-step around 0. Its bounds are instead
symmetric about 0, at ±the 95th percentile of the non-zero magnitudes, so a
neutral reading scores 0.5 and the scale spans how strong a reading gets
when there is one; with no non-zero value at all, the metric's natural
range.

Divergence is the exception to both: it only takes whole values from -3 to
3 (bullish strong to bearish strong), and its p95 magnitude (2) would score a
strong divergence like a moderate one. It always spans that full range.

The bounds in `score.py` came from:

    python -m asistrader.cli.calibrate_vigor --as-of 2026-11-24 --samples 12

Uses the configured DATABASE_URL and MARKET_DATA_* adapters.
"""

from __future__ import annotations

import argparse
import statistics
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from asistrader import market_data
from asistrader.db.database import SessionLocal
from asistrader.models.db import Ticker
from asistrader.services.vigor import WEIGHTS, Bounds, MetricKey, instrument_vigor

#: Metrics whose 0 is a neutral reading most instruments sit on: their bounds
#: are symmetric, from the non-zero magnitudes.
ZERO_NEUTRAL: frozenset[MetricKey] = frozenset({"divergence", "rsi_band"})

#: The range a metric can take, for a percentile range that collapses.
NATURAL_RANGE: Mapping[MetricKey, Bounds] = {
    "bullish": Bounds(0.0, 10.0),
    "divergence": Bounds(-3.0, 3.0),
    "rsi_band": Bounds(-30.0, 30.0),
}

#: Small whole-valued metrics that always span their full range, so every
#: strength scores apart.
FULL_RANGE: Mapping[MetricKey, Bounds] = {"divergence": Bounds(-3.0, 3.0)}

#: Days between pooled samples.
DEFAULT_STEP_DAYS = 30


@dataclass(frozen=True)
class MetricCalibration:
    key: MetricKey
    count: int
    p5: float | None
    p95: float | None
    proposed: Bounds | None
    note: str


def percentiles(values: Sequence[float]) -> tuple[float, float]:
    """The 5th and 95th percentile, linearly interpolated (numpy's default)."""
    if len(values) == 1:
        return values[0], values[0]
    cuts = statistics.quantiles(values, n=20, method="inclusive")
    return cuts[0], cuts[-1]


def calibrate_metric(key: MetricKey, values: Sequence[float]) -> MetricCalibration:
    """The p5–p95 range of `values` and the bounds proposed from it."""
    if not values:
        return MetricCalibration(key, 0, None, None, None, "no values")
    p5, p95 = percentiles(values)
    if key in FULL_RANGE:
        return MetricCalibration(key, len(values), p5, p95, FULL_RANGE[key], "full range")
    low, high, note = p5, p95, "p5–p95"
    if key in ZERO_NEUTRAL:
        nonzero = [abs(v) for v in values if v != 0]
        half = percentiles(nonzero)[1] if nonzero else 0.0
        low, high = -half, half
        note = f"±p95 of |non-zero| ({len(nonzero)} non-zero)"
    if high - low < 1e-12:
        natural = NATURAL_RANGE.get(key)
        if natural is None:
            return MetricCalibration(key, len(values), p5, p95, None, "collapsed, no natural range")
        low, high = natural.low, natural.high
        note += ", collapsed: natural range"
    return MetricCalibration(key, len(values), p5, p95, Bounds(low, high), note)


def sample_days(as_of: date, samples: int, step_days: int = DEFAULT_STEP_DAYS) -> list[date]:
    """`samples` days, `step_days` apart, ending on `as_of` (latest first)."""
    return [as_of - timedelta(days=step_days * i) for i in range(samples)]


def calibrate(
    session: Session,
    symbols: Sequence[str] | None = None,
    days: Sequence[date] | None = None,
) -> list[MetricCalibration]:
    """Calibrate every metric over `symbols` (default: every ticker), pooling
    their values on each of `days` (default: today)."""
    if not symbols:
        symbols = list(session.scalars(select(Ticker.symbol).order_by(Ticker.symbol)))
    bars = market_data.bars(session)
    values: dict[MetricKey, list[float]] = {key: [] for key in WEIGHTS}
    for day in days or [date.today()]:
        for result in instrument_vigor(bars, symbols, as_of=day).values():
            for metric in result.vigor.metrics:
                if metric.value is not None:
                    values[metric.key].append(metric.value)
    return [calibrate_metric(key, values[key]) for key in WEIGHTS]


def _fmt(v: float | None) -> str:
    return "—" if v is None else f"{v:.6g}"


def main(argv: list[str] | None = None, session: Session | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="asistrader.cli.calibrate_vigor",
        description="Propose Vigor's normalisation bounds from the tracked instruments.",
    )
    parser.add_argument("symbols", nargs="*", help="Limit to these symbols (default: all tickers).")
    parser.add_argument(
        "--as-of", type=date.fromisoformat, default=None, help="(Last) day to measure (default: today)."
    )
    parser.add_argument("--samples", type=int, default=1, help="Days to pool (default: 1, current values).")
    parser.add_argument(
        "--step-days", type=int, default=DEFAULT_STEP_DAYS, help="Days between samples (default: 30)."
    )
    args = parser.parse_args(argv)
    days = sample_days(args.as_of or date.today(), max(1, args.samples), args.step_days)

    owns_session = session is None
    if session is None:
        session = SessionLocal()
    try:
        rows = calibrate(session, args.symbols or None, days)
    finally:
        if owns_session:
            session.close()

    print(f"{len(days)} day(s) from {days[-1]} to {days[0]}")
    print(f"{'metric':<12} {'n':>5} {'p5':>12} {'p95':>12}  proposal")
    for row in rows:
        bounds = "—" if row.proposed is None else f"[{_fmt(row.proposed.low)}, {_fmt(row.proposed.high)}]"
        print(f"{row.key:<12} {row.count:>5} {_fmt(row.p5):>12} {_fmt(row.p95):>12}  {bounds} ({row.note})")
    print("\nBOUNDS: Mapping[MetricKey, Bounds] = {")
    for row in rows:
        if row.proposed is not None:
            print(f'    "{row.key}": Bounds({row.proposed.low!r}, {row.proposed.high!r}),')
    print("}")
    return 0 if all(row.proposed is not None for row in rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
