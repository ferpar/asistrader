"""POST /api/vigor: each instrument's Vigor with its per-metric breakdown,
from the adjusted closes the Bars port holds."""

from collections.abc import Iterator
from dataclasses import replace
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from asistrader.market_data import wiring
from asistrader.market_data.bars import Bar
from asistrader.market_data.bars.fake import FakeBars
from asistrader.services.vigor import VIGOR_WINDOW_DAYS

pytestmark = pytest.mark.usefixtures("signed_in")

TODAY = date.today()


@pytest.fixture
def bars() -> Iterator[FakeBars]:
    fake = FakeBars()
    previous = wiring.install(replace(wiring.current(), bars=wiring.shared(fake)))
    yield fake
    wiring.install(previous)


def give(bars: FakeBars, symbol: str, adj: list[float], raw: list[float] | None = None, last: date = TODAY) -> None:
    """Daily bars ending on `last`, adjusted closes `adj` (raw `raw`, default the same)."""
    raw = raw or adj
    first = last - timedelta(days=len(adj) - 1)
    bars.add_bars(
        symbol,
        [
            Bar(first + timedelta(days=i), r, r, r, r, a, 1000.0)
            for i, (r, a) in enumerate(zip(raw, adj))
        ],
    )


def vigor(client: TestClient, *symbols: str) -> dict:
    response = client.post("/api/vigor", json={"symbols": list(symbols)})
    assert response.status_code == 200, response.text
    return response.json()["data"]


UP = [100 * 1.002**i for i in range(300)]
DOWN = [100 * 0.998**i for i in range(300)]


def test_returns_a_score_with_its_breakdown(client: TestClient, bars: FakeBars) -> None:
    give(bars, "UP", UP)
    data = vigor(client, "UP")["UP"]
    assert 0 <= data["score"] <= 100
    assert data["as_of"] == TODAY.isoformat()
    assert [m["key"] for m in data["metrics"]] == ["trend_rate", "bullish", "divergence", "rsi_band", "change"]
    assert [m["weight"] for m in data["metrics"]] == [0.30, 0.25, 0.20, 0.15, 0.10]
    assert sum(m["contribution"] for m in data["metrics"]) == pytest.approx(data["score"])
    assert all(0 <= m["normalized"] <= 1 for m in data["metrics"])


def test_an_uptrend_outscores_a_downtrend(client: TestClient, bars: FakeBars) -> None:
    give(bars, "UP", UP)
    give(bars, "DOWN", DOWN)
    data = vigor(client, "UP", "DOWN")
    assert data["UP"]["score"] > data["DOWN"]["score"]


def test_an_instruments_vigor_doesnt_depend_on_what_else_is_asked(client: TestClient, bars: FakeBars) -> None:
    give(bars, "UP", UP)
    give(bars, "DOWN", DOWN)
    give(bars, "FLAT", [100.0] * 300)
    alone = vigor(client, "UP")["UP"]
    together = vigor(client, "DOWN", "UP", "FLAT")["UP"]
    assert alone == together


def test_measures_adjusted_closes(client: TestClient, bars: FakeBars) -> None:
    # Raw closes fall (dividends paid out); the adjusted ones rise.
    give(bars, "DIV", UP, raw=DOWN)
    give(bars, "UP", UP)
    assert vigor(client, "DIV")["DIV"] == vigor(client, "UP")["UP"]


def test_reads_only_the_window(client: TestClient, bars: FakeBars) -> None:
    give(bars, "UP", UP)
    windowed = vigor(client, "UP")["UP"]
    # Older history outside the window changes nothing.
    give(bars, "UP", DOWN, last=TODAY - timedelta(days=VIGOR_WINDOW_DAYS + 1))
    assert vigor(client, "UP")["UP"] == windowed


def test_a_symbol_without_closes_has_no_score(client: TestClient, bars: FakeBars) -> None:
    data = vigor(client, "nope")
    assert set(data) == {"nope"}
    assert data["nope"]["score"] is None
    assert data["nope"]["as_of"] is None
    assert all(m["value"] is None and m["contribution"] is None for m in data["nope"]["metrics"])


def test_short_history_scores_on_the_metrics_it_has(client: TestClient, bars: FakeBars) -> None:
    give(bars, "NEW", UP[:60])
    metrics = {m["key"]: m for m in vigor(client, "NEW")["NEW"]["metrics"]}
    assert metrics["bullish"]["value"] is None  # no SMA200 yet
    assert metrics["trend_rate"]["value"] is not None  # LR20/LR50 are
    assert sum(m["contribution"] or 0 for m in metrics.values()) == pytest.approx(
        vigor(client, "NEW")["NEW"]["score"]
    )


def test_answers_are_keyed_by_the_symbol_as_requested(client: TestClient, bars: FakeBars) -> None:
    give(bars, "UP", UP)
    data = vigor(client, "up")
    assert data["up"]["score"] is not None


def test_needs_a_signed_in_user(bars: FakeBars, client: TestClient) -> None:
    client.headers.pop("Authorization", None)
    assert client.post("/api/vigor", json={"symbols": ["UP"]}).status_code == 401
