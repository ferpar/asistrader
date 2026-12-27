"""`asistrader.cli.vigor_parity`: Vigor's definition and the final Vigor of
close series, as the Vigor parity fixture's generator records them."""

import hashlib
import io
import json

from asistrader.cli.vigor_parity import main
from asistrader.services.vigor import BOUNDS, VIGOR_WINDOW_DAYS, WEIGHTS, vigor_of_closes
from asistrader.services.vigor.history import FORMULA_VERSION, bounds_version


def run(series: list[list[float]]) -> dict:
    out = io.StringIO()
    assert main(io.StringIO(json.dumps(series)), out) == 0
    return json.loads(out.getvalue())


def test_it_writes_each_series_vigor_and_the_bounds_version() -> None:
    rising = [100 * 1.001**i for i in range(260)]

    first, empty = run([rising, []])["vigors"]

    vigor = vigor_of_closes(rising)
    assert first["score"] == vigor.score
    assert [m["key"] for m in first["metrics"]] == ["trend_rate", "bullish", "divergence", "rsi_band", "change"]
    assert first["metrics"][0] == {
        "key": "trend_rate",
        "value": vigor.metrics[0].value,
        "normalized": vigor.metrics[0].normalized,
        "weight": vigor.metrics[0].weight,
        "contribution": vigor.metrics[0].contribution,
    }
    assert first["bounds_version"] == bounds_version()
    assert empty["score"] is None
    assert all(m["value"] is None and m["contribution"] is None for m in empty["metrics"])


def test_it_writes_vigors_definition() -> None:
    definition = run([])["definition"]

    assert definition["metrics"] == list(WEIGHTS)
    assert definition["weights"] == dict(WEIGHTS)
    assert definition["bounds"] == {k: {"low": b.low, "high": b.high} for k, b in BOUNDS.items()}
    assert definition["window_days"] == VIGOR_WINDOW_DAYS
    assert definition["formula_version"] == FORMULA_VERSION
    assert definition["bounds_version"] == bounds_version()
    digest = hashlib.sha256(definition["bounds_version_input"].encode()).hexdigest()
    assert digest[:16] == definition["bounds_version"]
    assert set(definition["rules"]) == {"metrics", "normalized", "contribution", "score", "window", "bounds_version"}
