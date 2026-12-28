"""An agent plays a Simulation through the MCP server (#156), driven by the
MCP SDK's own client over streamable HTTP against the app, on the test
database: start, read the Radar, buy, advance to the Horizon, read the
Reveal. The Simulation jobs run as the `simulation` worker would."""

import math
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx2
import pytest
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy.orm import Session

from asistrader.main import app
from asistrader.market_data.bars import Bar
from asistrader.market_data.bars.fake import FakeBars
from asistrader.mcp_server import endpoint, server
from asistrader.models.db import RadarPreset, Simulation, SimulationMode, SimulationOrder, Ticker, User
from asistrader.services.api_key_service import create_api_key
from asistrader.simulation import radar_store

from .conftest import DAYS, INSTRUMENTS

ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


@asynccontextmanager
async def mcp_client(key: str) -> AsyncIterator[Client]:
    """The SDK's client, connected to `/mcp` with `key`."""
    http = httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app),
        base_url="http://testserver",
        headers={"Authorization": f"Bearer {key}"},
    )
    async with http, endpoint.endpoint.running():
        async with Client(streamable_http_client("http://testserver/mcp", http_client=http)) as client:
            yield client


async def call(client: Client, tool: str, **arguments: Any) -> dict[str, Any]:
    result = await client.call_tool(tool, arguments)
    assert not result.is_error, result.content
    return result.structured_content


async def refused(client: Client, tool: str, **arguments: Any) -> str:
    result = await client.call_tool(tool, arguments)
    assert result.is_error
    return " ".join(getattr(block, "text", "") for block in result.content)


@pytest.fixture
def agent_key(db_session: Session, sample_user: User) -> str:
    return create_api_key(db_session, sample_user.id, "Claude")[1]


@pytest.fixture
def no_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pending reads answer at once instead of waiting ~10 s."""
    monkeypatch.setattr(server, "PENDING_WAIT_SECONDS", 0.0)


def strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for k, v in value.items() for s in [k, *strings(v)]]
    if isinstance(value, list):
        return [s for v in value for s in strings(v)]
    return []


def assert_blind(value: Any) -> None:
    """No Symbol, name or date in what an agent reads before its Reveal."""
    text = " ".join(strings(value))
    for symbol, (_, _, name) in INSTRUMENTS.items():
        assert symbol not in text and name not in text
    assert "GSPC" not in text and "S&P" not in text
    assert not ISO_DATE.search(text)


@pytest.mark.usefixtures("no_wait")
async def test_an_agent_plays_a_simulation_end_to_end(
    agent_key: str, run_jobs, db_session: Session
) -> None:
    async with mcp_client(agent_key) as client:
        names = {tool.name for tool in (await client.list_tools()).tools}
        assert {"start_simulation", "get_radar", "place_buy", "advance", "get_reveal"} <= names

        started = await call(client, "start_simulation", horizon_months=3, currency="USD")
        sid = started["id"]
        assert started["mode"] == "blind" and started["status"] == "active"
        assert started["player"]["name"] == "Claude"
        assert (await call(client, "get_radar", simulation_id=sid))["status"] == "pending"

        await run_jobs()
        radar = await call(client, "get_radar", simulation_id=sid, limit=2)
        assert radar["status"] == "ready"
        assert radar["instruments_on_radar"] == 3 and radar["matched"] == 3
        assert len(radar["rows"]) == 2
        assert radar["columns"][0] == "id" and radar["benchmark"][0] == "Benchmark A"
        assert_blind(radar)
        alias = radar["rows"][0][0]
        assert re.fullmatch(r"Instrument \d+", alias)

        card = (await call(client, "get_card", simulation_id=sid, alias=alias))["card"]
        assert card["id"] == alias and len(card["rsi"]["series"]) == 253
        assert_blind(card)
        bars = await call(client, "get_bars", simulation_id=sid, alias=alias, days=30)
        assert len(bars["closes"]) == 30 and bars["first_session_offset"] == -29
        assert bars["closes"][-1] == pytest.approx(card["last_close"]["close"], rel=1e-6)

        assert "rationale" in await refused(client, "place_buy", simulation_id=sid, alias=alias, amount=5000)
        assert "Rationale" in await refused(
            client, "place_buy", simulation_id=sid, alias=alias, amount=5000, rationale="  "
        )
        buy = await call(
            client, "place_buy", simulation_id=sid, alias=alias, amount=5000, rationale="Steady uptrend"
        )
        assert buy["status"] == "pending"

        moved = await call(client, "advance", simulation_id=sid, sessions=5)
        assert moved["sessions_elapsed"] == 5
        assert [o["status"] for o in (await call(client, "list_orders", simulation_id=sid))["orders"]] == ["filled"]
        portfolio = await call(client, "get_portfolio", simulation_id=sid)
        assert [h["instrument"] for h in portfolio["holdings"]] == [alias]
        assert_blind(portfolio)
        sell = await call(
            client, "place_sell", simulation_id=sid, alias=alias, fraction=0.5, rationale="Take half off"
        )
        assert sell["status"] == "pending"

        await run_jobs()
        assert "Neither was given" in await refused(client, "advance", simulation_id=sid)
        assert "not both" in await refused(client, "advance", simulation_id=sid, sessions=5, to_horizon=True)
        ended = await call(client, "advance", simulation_id=sid, to_horizon=True)
        assert ended["status"] == "revealing"
        assert "Horizon" in await refused(client, "advance", simulation_id=sid, to_horizon=True)
        assert (await call(client, "get_reveal", simulation_id=sid))["status"] == "pending"

        await run_jobs()
        revealed = await call(client, "get_reveal", simulation_id=sid)
        assert revealed["status"] == "ready"
        assert revealed["benchmark"]["symbol"] == "^GSPC"
        assert [o["rationale"] for o in revealed["orders"]] == ["Steady uptrend", "Take half off"]
        bought = next(i for i in revealed["instruments"] if i["alias"] == alias)
        assert bought["symbol"] in INSTRUMENTS

        trained = await call(client, "training_record")
        assert [r["player"]["name"] for r in trained["players"]] == ["Claude"]
        horizon = trained["players"][0]["horizons"][0]
        assert horizon["horizon_months"] == 3 and [s["simulation_id"] for s in horizon["simulations"]] == [sid]

        listed = await call(client, "list_simulations")
        assert [(s["id"], s["status"]) for s in listed["simulations"]] == [(sid, "revealed")]
        assert (await call(client, "get_simulation", simulation_id=sid))["status"] == "revealed"


async def test_an_agent_cant_start_a_named_simulation_or_name_the_benchmark(
    agent_key: str, db_session: Session
) -> None:
    async with mcp_client(agent_key) as client:
        start = next(t for t in (await client.list_tools()).tools if t.name == "start_simulation")
        assert set(start.input_schema["properties"]) == {"horizon_months", "currency", "capital", "fee"}
        assert_blind(start.model_dump(mode="json"))
        await call(client, "start_simulation", horizon_months=3, mode="named", start_date="2019-06-03")
    # Whatever it sends, an agent's Simulation is Blind, on a date of the server's choosing.
    simulation = db_session.query(Simulation).one()
    assert simulation.mode is SimulationMode.BLIND


async def test_a_sell_needs_a_rationale_too(agent_key: str, run_jobs) -> None:
    async with mcp_client(agent_key) as client:
        sid = (await call(client, "start_simulation", horizon_months=3, currency="USD"))["id"]
        await run_jobs()
        alias = (await call(client, "get_radar", simulation_id=sid))["rows"][0][0]

        assert await refused(client, "place_sell", simulation_id=sid, alias=alias, fraction=1)
        assert await refused(client, "place_sell", simulation_id=sid, alias=alias, fraction=1, rationale="")


async def test_get_radar_filters_by_a_preset_and_reports_its_trade_settings(
    agent_key: str, run_jobs, db_session: Session, sample_user: User
) -> None:
    preset = RadarPreset(
        user_id=sample_user.id,
        name="Momentum",
        config={"ticker": {"activity": "hasOpen"}, "sort": {"key": "momentum", "dir": "desc"}},
    )
    db_session.add(preset)
    db_session.commit()
    async with mcp_client(agent_key) as client:
        sid = (await call(client, "start_simulation", horizon_months=3, currency="USD"))["id"]
        await run_jobs()

        presets = await call(client, "list_radar_presets")
        assert [p["name"] for p in presets["presets"]] == ["Momentum"]
        radar = await call(client, "get_radar", simulation_id=sid, preset_id=preset.id)
        assert radar["ignored_trade_settings"] == {"ticker.activity": "hasOpen"}
        momentum = [row[radar["columns"].index("momentum")] for row in radar["rows"]]
        assert momentum == sorted(momentum, reverse=True)
        # Inline settings override the Preset's.
        ascending = await call(client, "get_radar", simulation_id=sid, preset_id=preset.id, sort_dir="asc")
        assert [row[0] for row in ascending["rows"]] == [row[0] for row in reversed(radar["rows"])]
        # A search for a real Symbol finds nothing.
        assert (await call(client, "get_radar", simulation_id=sid, search="ACME"))["rows"] == []
        assert await refused(client, "get_radar", simulation_id=sid, preset_id=preset.id + 1)


async def test_get_radar_shows_sorts_and_filters_by_clean_momentum_and_the_stricter_trends(
    agent_key: str, run_jobs, db_session: Session, market: FakeBars
) -> None:
    # Whatever the random start date: RISE is stacked with every slope up,
    # DROP the opposite.
    for symbol, drift in (("RISE", 0.001), ("DROP", -0.001)):
        closes = [100 * math.exp(drift * i) for i in range(len(DAYS))]
        market.add_bars(symbol, [Bar(d, c, c, c, c, c, 1.0) for d, c in zip(DAYS, closes, strict=True)])
        db_session.add(Ticker(symbol=symbol, name=f"{symbol} Inc", currency="USD"))
    db_session.commit()
    async with mcp_client(agent_key) as client:
        sid = (await call(client, "start_simulation", horizon_months=3, currency="USD"))["id"]
        await run_jobs()
        radar = await call(client, "get_radar", simulation_id=sid, sort_key="cleanMomentum")
        stacked = await call(client, "get_radar", simulation_id=sid, structure="stacked")
        all_up = await call(client, "get_radar", simulation_id=sid, trend_sign="allUp")

    simulation = db_session.get(Simulation, sid)
    aliases = {i.symbol: f"Instrument {i.alias}" for i in simulation.instruments if i.kind == "instrument"}
    stored = radar_store.stored(db_session, simulation.simulation_date, "USD").instruments
    cards = {aliases[s]: e.card for s, e in stored.items()}
    assert len(cards) == len(INSTRUMENTS) + 2

    column = radar["columns"].index("clean_momentum")
    shown = {row[0]: row[column] for row in radar["rows"]}
    assert shown == {alias: pytest.approx(c.clean_momentum.score, abs=5e-4) for alias, c in cards.items()}
    assert shown != {row[0]: row[radar["columns"].index("momentum")] for row in radar["rows"]}
    assert radar["benchmark"][column] is None
    assert list(shown) == sorted(cards, key=lambda a: -cards[a].clean_momentum.score)

    def aliases_in(result: dict[str, Any]) -> set[str]:
        return {row[0] for row in result["rows"]}

    assert aliases_in(stacked) == {a for a, c in cards.items() if c.sma.bullish_score == 10}
    regressions = {a: c.linear_regression for a, c in cards.items()}
    assert aliases_in(all_up) == {
        a for a, lr in regressions.items() if min(lr.lr20.slope, lr.lr50.slope, lr.lr200.slope) > 0
    }
    for result in (stacked, all_up):
        assert aliases["RISE"] in aliases_in(result) and aliases["DROP"] not in aliases_in(result)


async def test_an_agent_reaches_only_its_own_simulations(
    agent_key: str, db_session: Session, sample_user: User
) -> None:
    other_key = create_api_key(db_session, sample_user.id, "Other agent")[1]
    async with mcp_client(other_key) as client:
        theirs = (await call(client, "start_simulation", horizon_months=3, currency="USD"))["id"]
    async with mcp_client(agent_key) as client:
        assert "not found" in await refused(client, "get_simulation", simulation_id=theirs)
        assert (await call(client, "list_simulations"))["simulations"] == []
        # A key's Training Record is its own: not the user's, nor another key's.
        record = await call(client, "training_record")
        assert [r["player"]["name"] for r in record["players"]] == ["Claude"]


async def test_a_pending_radar_is_waited_for(
    agent_key: str, run_jobs, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A tool reads the stored Radar again until it is stored or the wait is
    over; it never computes it."""
    monkeypatch.setattr(server, "PENDING_WAIT_SECONDS", 5.0)
    monkeypatch.setattr(server, "POLL_SECONDS", 0.05)
    reads = 0
    real = server.radar_rows.preset_radar

    def preset_radar(db, simulation, config, rng=None):
        nonlocal reads
        reads += 1
        if reads == 3:
            from asistrader.simulation import radar_store

            # The worker stores it meanwhile.
            radar_store.compute_and_store(db, simulation.simulation_date, simulation.currency)
        return real(db, simulation, config, rng)

    monkeypatch.setattr(server.radar_rows, "preset_radar", preset_radar)
    async with mcp_client(agent_key) as client:
        sid = (await call(client, "start_simulation", horizon_months=3, currency="USD"))["id"]
        queued = []
        monkeypatch.setattr(server.tasks, "queue_simulation_radar", lambda day, ccy: queued.append(day))
        radar = await call(client, "get_radar", simulation_id=sid)

    assert radar["status"] == "ready" and reads == 3
    # Queued again once, on the first pending read, not on every poll.
    assert len(queued) == 1


async def test_a_reveal_before_the_horizon_is_refused(agent_key: str) -> None:
    async with mcp_client(agent_key) as client:
        sid = (await call(client, "start_simulation", horizon_months=3, currency="USD"))["id"]
        assert "Horizon" in await refused(client, "get_reveal", simulation_id=sid)


async def test_orders_are_cancelled_and_listed(agent_key: str, run_jobs, db_session: Session) -> None:
    async with mcp_client(agent_key) as client:
        sid = (await call(client, "start_simulation", horizon_months=3, currency="USD"))["id"]
        await run_jobs()
        alias = (await call(client, "get_radar", simulation_id=sid))["rows"][0][0]
        buy = await call(client, "place_buy", simulation_id=sid, alias=alias, amount=1000, rationale="Try")

        cancelled = await call(client, "cancel_order", simulation_id=sid, order_id=buy["id"])
        assert cancelled["status"] == "cancelled"
        assert await refused(client, "cancel_order", simulation_id=sid, order_id=buy["id"])
        transactions = (await call(client, "list_transactions", simulation_id=sid))["transactions"]
        assert [t["kind"] for t in transactions] == ["deposit"]
        assert await refused(client, "advance", simulation_id=sid)
    assert db_session.query(SimulationOrder).one().rationale == "Try"
    assert db_session.query(Simulation).one().mode is SimulationMode.BLIND
