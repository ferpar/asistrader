"""Score the Vigor parity fixture's close series with the backend's Vigor.

Usage:
    python -m asistrader.cli.vigor_parity < series.json

Reads a JSON array of close series (each oldest first) on stdin and writes
on stdout a JSON object:

  * `definition`: what Vigor is (`definition()`): its weights, bounds,
    window, formula version and bounds version, and the rules that turn the
    metrics into a score, for readers who can't read this code;
  * `vigors`: each series' final Vigor as `vigor_of_closes` computes it
    (`services/vigor/score.py`): its `score`, its `metrics` (every
    `MetricScore`, in display order) and the `bounds_version` it was
    computed under (`services/vigor/history.py`).

The fixture generator (`frontend/scripts/generateVigorParity.ts`) runs it to
record Vigor's definition and each case's final Vigor in
`frontend/src/domain/vigor/__fixtures__/vigorParity.json`; the frontend has
no Vigor of its own to compute them with. Needs no database or market data.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Sequence
from dataclasses import asdict
from typing import IO, Any

from asistrader.services.vigor import BOUNDS, VIGOR_WINDOW_DAYS, WEIGHTS, vigor_of_closes
from asistrader.services.vigor.history import FORMULA_VERSION, bounds_version, bounds_version_input

#: How Vigor turns a close series into a score, in words; `definition()`
#: carries the numbers.
RULES: dict[str, str] = {
    "metrics": (
        "The raw `value` of each metric, Screening's technical metrics of the closes "
        "(services/vigor/indicators.py; in the fixture, each case's `expected.technical`). "
        "trend_rate: the mean of the annualised slopes of the 20-, 50- and 200-day linear "
        "regressions that can be computed (avgAnnualizedTir). "
        "bullish: the SMA structure, bullish pairs out of 10 (bullishScore). "
        "divergence: the signed RSI divergence strength, the bullish one's minus the bearish one's "
        "(weak 1, moderate 2, strong 3; 0 without one), and null when the series has no RSI "
        "(too short for one), where a 0 couldn't tell no divergence from can't tell (divergence, "
        "null when rsiLatest is null). "
        "rsi_band: 30 - RSI below 30, -(RSI - 70) above 70, 0 in between (rsiBand). "
        "change: the mean of the 5-day and 50-day average daily changes that can be computed (momentum). "
        "A metric that can't be computed is null."
    ),
    "normalized": (
        "min(1, max(0, (value - low) / (high - low))) with the metric's `bounds`: linear, "
        "low -> 0 and high -> 1, clamped outside them; null when the value is null."
    ),
    "contribution": (
        "100 * weight * normalized / present, where present is the sum of the `weights` of the "
        "metrics whose value is not null: a null metric drops out and the weights of the present "
        "ones renormalise. Null when the value is null."
    ),
    "score": (
        "The sum of the contributions of the present metrics, in display order (Python's sum(), "
        "compensated since Python 3.12; a plain sum agrees within rounding): 0-100. Null when no "
        "metric has a value."
    ),
    "window": (
        "AsisTrader scores a dated series on its points in the `window_days` calendar days ending "
        "on the day it scores (services/vigor/service.py, series_vigor). vigor_of_closes applies "
        "no window: a case's `closes` are scored whole."
    ),
    "bounds_version": (
        "The first 16 hex digits of the SHA-256 of `bounds_version_input`, encoded as UTF-8. That "
        "input is Python's json.dumps({\"formula\": formula_version, \"window\": window_days, "
        "\"weights\": weights, \"bounds\": {metric: [low, high]}}, sort_keys=True), with its "
        "default separators and floats in their shortest round-trip form."
    ),
}


def definition() -> dict[str, Any]:
    """Vigor's definition as the fixture records it."""
    return {
        "metrics": list(WEIGHTS),
        "weights": dict(WEIGHTS),
        "bounds": {key: {"low": b.low, "high": b.high} for key, b in BOUNDS.items()},
        "window_days": VIGOR_WINDOW_DAYS,
        "formula_version": FORMULA_VERSION,
        "bounds_version": bounds_version(),
        "bounds_version_input": bounds_version_input(),
        "rules": RULES,
    }


def vigor_record(closes: Sequence[float], version: str) -> dict[str, Any]:
    """A series' final Vigor as the fixture records it."""
    vigor = vigor_of_closes(closes)
    return {
        "score": vigor.score,
        "metrics": [asdict(m) for m in vigor.metrics],
        "bounds_version": version,
    }


def main(stdin: IO[str] | None = None, stdout: IO[str] | None = None) -> int:
    series = json.load(stdin or sys.stdin)
    version = bounds_version()
    out = {
        "definition": definition(),
        "vigors": [vigor_record(closes, version) for closes in series],
    }
    # Floats are written in their shortest round-trip form, so JSON.parse
    # reads back the very doubles Python computed.
    json.dump(out, stdout or sys.stdout, allow_nan=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
