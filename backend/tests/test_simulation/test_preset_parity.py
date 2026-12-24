"""The simulation engine's Preset filters and sorts show the Radar's rows.

`frontend/src/domain/radar/__fixtures__/presetParity.json` holds a universe
of dated series on one day, a set of stored Preset configs (trade-related
settings included) and, for each, the Symbols the Radar shows under it, in
its order (written by `frontend/scripts/generateVigorParity.ts` through
`frontend/src/domain/radar/testing/presetParity.ts`; the frontend checks it
too). The engine, on its own cards for those series, must return the same
rows in the same order.
"""

import json
from datetime import date
from pathlib import Path

import pytest

from asistrader.market_data.bars import CloseSeries
from asistrader.simulation.engine.cards import RadarCard, radar_card
from asistrader.simulation.engine.presets import preset_rows

FIXTURE = (
    Path(__file__).resolve().parents[3]
    / "frontend/src/domain/radar/__fixtures__/presetParity.json"
)
DATA = json.loads(FIXTURE.read_text())
PRESETS = DATA["presets"]


def card_of(given: dict) -> RadarCard:
    series = CloseSeries(
        dates=tuple(date.fromisoformat(d) for d in given["dates"]),
        close=tuple(given["closes"]),
        adj_close=tuple(given["adjCloses"]),
    )
    return radar_card(given["symbol"], series, date.fromisoformat(given["asOf"]))


CARDS = [card_of(c["input"]) for c in DATA["cards"]]
NAMES = {c["input"]["symbol"].upper(): c["name"] for c in DATA["cards"]}


def test_the_fixture_is_one_day_with_trade_settings_among_its_presets() -> None:
    assert len({c["input"]["asOf"] for c in DATA["cards"]}) == 1
    assert [c.symbol for c in CARDS] == [c["input"]["symbol"] for c in DATA["cards"]]
    configs = [p["config"] for p in PRESETS if isinstance(p["config"], dict)]
    assert any("trade" in c for c in configs)
    assert any(c.get("flatView") for c in configs)
    assert any((c.get("sort") or {}).get("key") == "closestToSL" for c in configs)


@pytest.fixture(params=PRESETS, ids=[p["name"] for p in PRESETS])
def preset(request: pytest.FixtureRequest) -> dict:
    return request.param


def test_the_rows_match_the_radar_in_order(preset: dict) -> None:
    rows = preset_rows(preset["config"], CARDS, NAMES).rows

    assert [c.symbol for c in rows] == preset["expected"]
