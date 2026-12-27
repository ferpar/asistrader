"""`asistrader.cli.vigor_parity`: the final Vigor of close series, as the
Vigor parity fixture's generator records it."""

import io
import json

from asistrader.cli.vigor_parity import main
from asistrader.services.vigor import vigor_of_closes
from asistrader.services.vigor.history import bounds_version


def test_it_writes_each_series_vigor_and_the_bounds_version() -> None:
    rising = [100 * 1.001**i for i in range(260)]
    out = io.StringIO()

    assert main(io.StringIO(json.dumps([rising, []])), out) == 0

    first, empty = json.loads(out.getvalue())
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
