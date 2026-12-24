"""The simulation engine's Radar cards equal the frontend's, field by field.

`frontend/src/domain/vigor/__fixtures__/vigorParity.json` (its `cards`) holds
dated series, the day each card stands on, and the card the Radar's
TypeScript draws from the series cut off at that day (written by
`frontend/scripts/generateVigorParity.ts` through
`frontend/src/domain/radar/testing/cardParity.ts`; the frontend checks it
too). The engine's card, camelCased, must have exactly the same fields, with
numbers equal within a tight tolerance.
"""

import dataclasses
import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from asistrader.market_data.bars import CloseSeries
from asistrader.simulation.engine.cards import radar_card

FIXTURE = (
    Path(__file__).resolve().parents[3]
    / "frontend/src/domain/vigor/__fixtures__/vigorParity.json"
)
CARDS = json.loads(FIXTURE.read_text())["cards"]

TOLERANCE = 1e-9


def camel(name: str) -> str:
    head, *rest = name.split("_")
    return head + "".join(part[:1].upper() + part[1:] for part in rest)


def as_json(value: Any) -> Any:
    """A card as the fixture records it: camelCased keys, ISO dates."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {camel(f.name): as_json(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, (list, tuple)):
        return [as_json(v) for v in value]
    if isinstance(value, date):
        return value.isoformat()
    return value


def differences(actual: Any, expected: Any, path: str = "card") -> list[str]:
    """Every field where `actual` and `expected` disagree."""
    if isinstance(expected, dict) and isinstance(actual, dict):
        if set(actual) != set(expected):
            return [f"{path}: keys {sorted(actual)} != {sorted(expected)}"]
        return [d for k in expected for d in differences(actual[k], expected[k], f"{path}.{k}")]
    if isinstance(expected, list) and isinstance(actual, list):
        if len(actual) != len(expected):
            return [f"{path}: {len(actual)} items != {len(expected)}"]
        return [d for i, (a, e) in enumerate(zip(actual, expected)) for d in differences(a, e, f"{path}[{i}]")]
    if isinstance(expected, bool) or isinstance(actual, bool) or isinstance(expected, str):
        return [] if actual == expected else [f"{path}: {actual!r} != {expected!r}"]
    if isinstance(expected, (int, float)) and isinstance(actual, (int, float)):
        if actual == pytest.approx(expected, rel=TOLERANCE, abs=TOLERANCE):
            return []
        return [f"{path}: {actual!r} != {expected!r}"]
    return [] if actual == expected else [f"{path}: {actual!r} != {expected!r}"]


@pytest.fixture(params=CARDS, ids=[c["name"] for c in CARDS])
def case(request: pytest.FixtureRequest) -> dict:
    return request.param


def test_the_fixture_covers_both_kinds_divergence_lines_momentum_and_cut_offs() -> None:
    assert {c["input"]["kind"] for c in CARDS} == {"instrument", "benchmark"}
    divergences = [c["expected"]["rsi"]["divergence"] for c in CARDS]
    assert any(d["bearish"] for d in divergences) and any(d["bullish"] for d in divergences)
    assert any((c["expected"]["momentum"] or {}).get("score") is not None for c in CARDS)
    assert any(any(d > c["input"]["asOf"] for d in c["input"]["dates"]) for c in CARDS)


def test_the_card_matches_the_radar_field_by_field(case: dict) -> None:
    given = case["input"]
    series = CloseSeries(
        dates=tuple(date.fromisoformat(d) for d in given["dates"]),
        close=tuple(given["closes"]),
        adj_close=tuple(given["adjCloses"]),
    )

    card = radar_card(
        given["symbol"],
        series,
        date.fromisoformat(given["asOf"]),
        benchmark=given["kind"] == "benchmark",
    )

    assert differences(as_json(card), case["expected"]) == []
