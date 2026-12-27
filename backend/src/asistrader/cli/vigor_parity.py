"""Score the Vigor parity fixture's close series with the backend's Vigor.

Usage:
    python -m asistrader.cli.vigor_parity < series.json

Reads a JSON array of close series (each oldest first) on stdin and writes
on stdout a JSON array with each series' final Vigor as `vigor_of_closes`
computes it (`services/vigor/score.py`): its `score`, its `metrics` (every
`MetricScore`, in display order) and the `bounds_version` it was computed
under (`services/vigor/history.py`).

The fixture generator (`frontend/scripts/generateVigorParity.ts`) runs it to
record each case's final Vigor in
`frontend/src/domain/vigor/__fixtures__/vigorParity.json`; the frontend has
no Vigor of its own to compute it with. Needs no database or market data.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Sequence
from dataclasses import asdict
from typing import IO, Any

from asistrader.services.vigor import vigor_of_closes
from asistrader.services.vigor.history import bounds_version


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
    records = [vigor_record(closes, version) for closes in series]
    # Floats are written in their shortest round-trip form, so JSON.parse
    # reads back the very doubles Python computed.
    json.dump(records, stdout or sys.stdout, allow_nan=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
