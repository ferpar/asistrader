"""The MCP server's tools (#156, ADR 0011): an AI agent plays Simulations.

Each tool is a thin call into the Simulation's services, as the REST
endpoints (`api/simulations.py`) are: no rule lives here. The Player is the
agent behind the request's API key, which the endpoint (`endpoint.py`)
authenticated and put on the request's scope (`API_KEY_SCOPE`). An agent
always plays Blind (`service.start_simulation` refuses it a Named
Simulation), so what it reads names no instrument, date or price level.

A Radar or a Reveal not stored yet is `pending`; the tools that need one
wait up to `PENDING_WAIT_SECONDS` for the worker to store it, reading the
stored state again every `POLL_SECONDS` (never computing it), before
answering `pending`.

Tools run their reads and writes on a worker thread, each in a database
session of its own (`session_factory`).
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from decimal import Decimal
from typing import Annotated, Any, Literal, TypeVar

import anyio
import anyio.to_thread
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from asistrader import tasks
from asistrader.auth.dependencies import Player
from asistrader.db.database import SessionLocal
from asistrader.market_data.bars import BarsUnavailableError
from asistrader.market_data.fx import FxUnavailableError
from asistrader.market_data.instruments import InstrumentsUnavailableError
from asistrader.market_data.splits import SplitsUnavailableError
from asistrader.models.db import (
    ApiKey,
    RadarPreset,
    Simulation,
    SimulationMode,
    SimulationOrderSide,
    SimulationStatus,
)
from asistrader.models.schemas import SimulationCardSchema
from asistrader.services.portfolio_computation_service import PortfolioReplayError
from asistrader.simulation import clock, closes, orders, portfolio_views, presentation, radar_rows, reveal, service
from asistrader.simulation.engine.presets import (
    DivergenceFilter,
    MomentumFilter,
    RsiZoneFilter,
    SortDir,
    StructureFilter,
    TrendSignFilter,
)

#: Where the endpoint puts the authenticated API key's id on the request's scope.
API_KEY_SCOPE = "asistrader.api_key_id"
#: How long a tool waits for a pending Radar or Reveal, and how often it looks.
PENDING_WAIT_SECONDS = 10.0
POLL_SECONDS = 0.5
#: The most rows `get_radar` returns.
MAX_ROWS = 50

session_factory: Callable[[], Session] = SessionLocal

INSTRUCTIONS = """\
AsisTrader Simulations: you are placed on a hidden past date and choose
instruments from that day's Radar, with nothing after it visible. Always
Blind: instruments are aliases ("Instrument 17"), the Benchmark is
"Benchmark A", prices are rebased to 100 and dates are hidden (sessions are
counted instead). Start one with start_simulation, read the Radar with
get_radar (compact rows) and get_card / get_bars (one card in full), place
Buys (an amount of Cash) and Sells (a fraction of a holding) with a
Rationale, and advance the clock: orders fill at the next session's open
when the clock moves past their day. At the Horizon the Simulation is
scored against the Benchmark, the equal-weight universe and the top
instruments by Vigor (get_reveal), which also discloses what was hidden."""

server = MCPServer(name="asistrader", title="AsisTrader Simulations", instructions=INSTRUCTIONS, log_level=None)

T = TypeVar("T")


# --- Plumbing ----------------------------------------------------------------


def _api_key_id(ctx: Context) -> int:
    request = ctx.request_context.request
    key_id = request.scope.get(API_KEY_SCOPE) if request is not None else None
    if key_id is None:
        raise ToolError("Not authenticated")
    return key_id


@contextmanager
def _session() -> Iterator[Session]:
    db = session_factory()
    try:
        yield db
    finally:
        db.close()


def _player(db: Session, key_id: int) -> Player:
    api_key = db.get(ApiKey, key_id)
    if api_key is None or api_key.revoked_at is not None:
        raise ToolError("Invalid API key")
    return Player(user=api_key.user_rel, api_key=api_key)


def _simulation(db: Session, player: Player, simulation_id: int) -> Simulation:
    try:
        return service.get_simulation(db, player, simulation_id)
    except service.SimulationNotFoundError as e:
        raise ToolError(str(e)) from e


def _replay_error(simulation: Simulation, e: PortfolioReplayError) -> ToolError:
    """Its message names Symbols and dates: a Blind Simulation gets a
    generic one (as `api/simulations.py`)."""
    if presentation.is_blind(simulation):
        return ToolError("The Simulated Portfolio can't be valued right now")
    return ToolError(str(e))


_UNAVAILABLE = (BarsUnavailableError, FxUnavailableError, InstrumentsUnavailableError, SplitsUnavailableError)


def _play(ctx: Context, work: Callable[[Session, Player], T]) -> Callable[[], T]:
    """`work` in a session of its own, for the request's Player, turning the
    services' refusals into tool errors."""
    key_id = _api_key_id(ctx)

    def run() -> T:
        with _session() as db:
            try:
                return work(db, _player(db, key_id))
            except _UNAVAILABLE as e:
                raise ToolError("Market data is unavailable right now. Try again later.") from e

    return run


async def _call(ctx: Context, work: Callable[[Session, Player], T]) -> T:
    return await anyio.to_thread.run_sync(_play(ctx, work))


async def _waiting(ctx: Context, work: Callable[[Session, Player], T], pending: Callable[[T], bool]) -> T:
    """`work`'s answer, read again until it isn't `pending` or
    `PENDING_WAIT_SECONDS` have passed."""
    deadline = anyio.current_time() + PENDING_WAIT_SECONDS
    while True:
        result = await _call(ctx, work)
        if not pending(result) or anyio.current_time() + POLL_SECONDS > deadline:
            return result
        await anyio.sleep(POLL_SECONDS)


def _requeue_radar(simulation: Simulation) -> None:
    """A pending Radar is queued again, in case its job was lost (as the
    REST endpoint does)."""
    tasks.queue_simulation_radar(simulation.simulation_date, simulation.currency)


def _num(value: float | None, digits: int = 4) -> float | None:
    return None if value is None else round(value, digits)


# --- Simulations -------------------------------------------------------------


@server.tool()
async def start_simulation(
    ctx: Context,
    horizon_months: Annotated[Literal[3, 6, 12], Field(description="How long the Simulation runs")],
    mode: Annotated[Literal["blind", "named"], Field(description="Agents always play Blind")] = "blind",
    benchmark: Annotated[str | None, Field(description="A stored Benchmark's Symbol (default ^GSPC)")] = None,
    currency: Annotated[str | None, Field(description="Every price is in it (default the user's)")] = None,
    capital: Annotated[float | None, Field(gt=0, description="Starting Cash (default 10,000)")] = None,
    fee: Annotated[float | None, Field(ge=0, lt=0.1, description="Fee per fill, a fraction (default 0.001)")] = None,
) -> dict[str, Any]:
    """Start a Blind Simulation on a random past date. Its Radar is computed
    in the background: read it with get_radar."""

    def work(db: Session, player: Player) -> dict[str, Any]:
        settings = service.SimulationSettings(
            mode=SimulationMode(mode),
            horizon_months=horizon_months,
            benchmark=benchmark,
            currency=currency,
            capital=None if capital is None else Decimal(str(capital)),
            fee=None if fee is None else Decimal(str(fee)),
        )
        try:
            simulation = service.start_simulation(db, player, settings)
        except service.SimulationError as e:
            raise ToolError(str(e)) from e
        tasks.queue_simulation_radar(simulation.simulation_date, simulation.currency)
        return service.simulation_views(db, [simulation])[0].model_dump(mode="json")

    return await _call(ctx, work)


@server.tool()
async def list_simulations(ctx: Context) -> dict[str, Any]:
    """Your Simulations, newest first, with their status."""

    def work(db: Session, player: Player) -> dict[str, Any]:
        views = service.simulation_views(db, service.list_simulations(db, player))
        return {"simulations": [v.model_dump(mode="json") for v in views]}

    return await _call(ctx, work)


@server.tool()
async def get_simulation(ctx: Context, simulation_id: int) -> dict[str, Any]:
    """A Simulation's settings and status: `active`, `revealing` (at its
    Horizon, the Reveal being computed), `revealed` or `reveal_failed`;
    sessions elapsed since the start; whether its Radar is ready."""

    def work(db: Session, player: Player) -> dict[str, Any]:
        simulation = _simulation(db, player, simulation_id)
        return service.simulation_views(db, [simulation])[0].model_dump(mode="json")

    return await _call(ctx, work)


# --- The Radar ---------------------------------------------------------------

ROW_COLUMNS = (
    "id",
    "close",
    "sma_structure",
    "lr50_slope_pct",
    "lr50_r2",
    "lr200_slope_pct",
    "rsi",
    "divergence",
    "momentum",
    "avg_change_pct_5d",
    "avg_change_pct_50d",
)


def compact_row(card: SimulationCardSchema) -> list[Any]:
    """A card's key numbers, in `ROW_COLUMNS`' order."""
    divergence = card.rsi.divergence
    kinds = [k for k, line in (("bullish", divergence.bullish), ("bearish", divergence.bearish)) if line]
    lr = card.linear_regression
    return [
        card.id,
        _num(card.last_close.close if card.last_close else None, 2),
        card.sma.structure,
        _num(lr.lr50.slope_pct),
        _num(lr.lr50.r2, 3),
        _num(lr.lr200.slope_pct),
        _num(card.rsi.latest, 1),
        "+".join(kinds) or None,
        _num(card.momentum.score if card.momentum else None, 3),
        _num(card.price_changes.avg_change_pct_5d),
        _num(card.price_changes.avg_change_pct_50d),
    ]


def _inline_config(base: Any, **inline: Any) -> dict[str, Any]:
    """A Preset config (`base`, a stored Preset's, or none) with the inline
    filters and sort set over it."""
    config = dict(base) if isinstance(base, dict) else {}
    ticker = dict(config.get("ticker") or {})
    for name, key in (
        ("structure", "structure"),
        ("trend_sign", "trendSign"),
        ("momentum", "momentum"),
        ("rsi_zone", "rsiZone"),
        ("divergence", "divergence"),
        ("search", "search"),
    ):
        if inline[name] is not None:
            ticker[key] = inline[name]
    config["ticker"] = ticker
    if inline["sort_key"] is not None or inline["sort_dir"] is not None:
        sort = dict(config.get("sort") or {})
        if inline["sort_key"] is not None:
            sort["key"] = inline["sort_key"]
        if inline["sort_dir"] is not None:
            sort["dir"] = inline["sort_dir"]
        config["sort"] = sort
    return config


@server.tool()
async def list_radar_presets(ctx: Context) -> dict[str, Any]:
    """Your saved Radar Presets, to filter and sort get_radar by. Their
    settings about Trades don't apply in a Simulation."""

    def work(db: Session, player: Player) -> dict[str, Any]:
        presets = db.scalars(
            select(RadarPreset).where(RadarPreset.user_id == player.user.id).order_by(RadarPreset.name)
        )
        return {"presets": [{"id": p.id, "name": p.name, "config": p.config} for p in presets]}

    return await _call(ctx, work)


@server.tool()
async def get_radar(
    ctx: Context,
    simulation_id: int,
    preset_id: Annotated[int | None, Field(description="A Radar Preset to filter and sort by")] = None,
    structure: StructureFilter | None = None,
    trend_sign: TrendSignFilter | None = None,
    momentum: MomentumFilter | None = None,
    rsi_zone: RsiZoneFilter | None = None,
    divergence: DivergenceFilter | None = None,
    search: Annotated[str | None, Field(description="Matches aliases")] = None,
    sort_key: Literal["symbol", "lrSlope50", "momentum", "rsi", "divergenceStrength"] | None = None,
    sort_dir: SortDir | None = None,
    limit: Annotated[int, Field(ge=1, le=MAX_ROWS)] = 20,
) -> dict[str, Any]:
    """The Simulation Date's Radar as compact rows, one per instrument (see
    `columns`), filtered and sorted by a Radar Preset and/or inline filters
    (inline ones override the Preset's), at most `limit` rows. Prices are
    rebased; slopes and changes are fractions. `ignored_trade_settings`
    lists the Preset's settings about Trades, which don't apply here. Waits
    about 10 s for a pending Radar before answering `pending`."""
    inline = dict(
        structure=structure,
        trend_sign=trend_sign,
        momentum=momentum,
        rsi_zone=rsi_zone,
        divergence=divergence,
        search=search,
        sort_key=sort_key,
        sort_dir=sort_dir,
    )

    def work(db: Session, player: Player) -> dict[str, Any]:
        simulation = _simulation(db, player, simulation_id)
        base = None
        if preset_id is not None:
            preset = db.scalar(
                select(RadarPreset).where(RadarPreset.id == preset_id, RadarPreset.user_id == player.user.id)
            )
            if preset is None:
                raise ToolError(f"Radar Preset {preset_id} not found")
            base = preset.config
        picked = radar_rows.preset_radar(db, simulation, _inline_config(base, **inline))
        if picked.status == "pending":
            _requeue_radar(simulation)
        return {
            "simulation_id": simulation.id,
            "status": picked.status,
            "sessions_elapsed": picked.sessions_elapsed,
            "date": None if presentation.is_blind(simulation) else simulation.simulation_date.isoformat(),
            "instruments_on_radar": picked.total,
            "matched": len(picked.rows),
            "ignored_trade_settings": picked.ignored_trade_settings,
            "columns": list(ROW_COLUMNS),
            "rows": [compact_row(card) for card in picked.rows[:limit]],
            "benchmark": compact_row(picked.benchmark) if picked.benchmark else None,
        }

    return await _waiting(ctx, work, lambda r: r["status"] == "pending")


@server.tool()
async def get_card(
    ctx: Context,
    simulation_id: int,
    alias: Annotated[str, Field(description='A card id from get_radar: "Instrument 17", or "Benchmark A"')],
) -> dict[str, Any]:
    """One card of the Simulation Date's Radar in full: SMAs, regressions,
    average changes, Momentum, and RSI(14) with its series (the Benchmark's
    last 253 sessions), pivots and divergence lines. Waits about 10 s for a
    pending Radar."""

    def work(db: Session, player: Player) -> dict[str, Any]:
        simulation = _simulation(db, player, simulation_id)
        response = service.radar_response(db, simulation)
        if response.status == "pending":
            _requeue_radar(simulation)
            return {"simulation_id": simulation.id, "status": "pending", "card": None}
        wanted = alias.strip().casefold()
        cards = [*response.instruments, *([response.benchmark] if response.benchmark else [])]
        card = next((c for c in cards if c.id.casefold() == wanted), None)
        if card is None:
            raise ToolError(f"{alias} isn't on the Radar of the Simulation Date")
        return {"simulation_id": simulation.id, "status": "ready", "card": card.model_dump(mode="json")}

    return await _waiting(ctx, work, lambda r: r["status"] == "pending")


@server.tool()
async def get_bars(
    ctx: Context,
    simulation_id: int,
    alias: Annotated[str, Field(description='A card id from get_radar: "Instrument 17", or "Benchmark A"')],
    days: Annotated[int, Field(ge=1, le=closes.MAX_SESSIONS, description="Sessions back")] = 60,
) -> dict[str, Any]:
    """A card's closes over its last `days` sessions, oldest first, rebased
    like its card (its last close is the card's). Sessions are the
    Benchmark's; a close carries over a session the instrument didn't
    trade. Waits about 10 s for a pending Radar."""

    def work(db: Session, player: Player) -> dict[str, Any]:
        simulation = _simulation(db, player, simulation_id)
        try:
            found = closes.card_closes(db, simulation, alias, days)
        except closes.UnknownCardError as e:
            raise ToolError(str(e)) from e
        if found is None:
            _requeue_radar(simulation)
            return {"simulation_id": simulation.id, "status": "pending", "id": alias, "closes": []}
        return {
            "simulation_id": simulation.id,
            "status": "ready",
            "id": found.id,
            "first_session_offset": 1 - len(found.closes),
            "closes": [_num(c) for c in found.closes],
            "dates": None if found.dates is None else [d.isoformat() for d in found.dates],
        }

    return await _waiting(ctx, work, lambda r: r["status"] == "pending")


# --- Choices and the clock ---------------------------------------------------


def _order(
    ctx: Context, simulation_id: int, request: orders.OrderRequest
) -> Callable[[Session, Player], dict[str, Any]]:
    def work(db: Session, player: Player) -> dict[str, Any]:
        simulation = _simulation(db, player, simulation_id)
        try:
            order = orders.place_order(db, player, simulation, request)
        except orders.ChoiceError as e:
            raise ToolError(str(e)) from e
        except PortfolioReplayError as e:
            raise _replay_error(simulation, e) from e
        return portfolio_views.order_views(db, simulation, [order])[0].model_dump(mode="json")

    return work


Rationale = Annotated[str, Field(min_length=1, max_length=2000, description="Why: shown beside it in the Reveal")]


@server.tool()
async def place_buy(
    ctx: Context,
    simulation_id: int,
    alias: Annotated[str, Field(description='An instrument from get_radar, e.g. "Instrument 17"')],
    amount: Annotated[float, Field(gt=0, description="Cash to spend, fee included")],
    rationale: Rationale,
) -> dict[str, Any]:
    """Buy an instrument with `amount` of Cash on the Simulation Date. The
    order is pending (cancel_order can cancel it) until the clock moves
    past the day, then fills at the next session's open."""
    request = orders.OrderRequest(
        side=SimulationOrderSide.BUY, instrument=alias, amount=Decimal(str(amount)), rationale=rationale
    )
    return await _call(ctx, _order(ctx, simulation_id, request))


@server.tool()
async def place_sell(
    ctx: Context,
    simulation_id: int,
    alias: Annotated[str, Field(description='A held instrument, e.g. "Instrument 17"')],
    fraction: Annotated[float, Field(gt=0, le=1, description="The part of the holding to sell (1 = all)")],
    rationale: Rationale,
) -> dict[str, Any]:
    """Sell a fraction of a holding on the Simulation Date. Pending until
    the clock moves past the day, then fills at the next session's open."""
    request = orders.OrderRequest(
        side=SimulationOrderSide.SELL, instrument=alias, fraction=Decimal(str(fraction)), rationale=rationale
    )
    return await _call(ctx, _order(ctx, simulation_id, request))


@server.tool()
async def cancel_order(ctx: Context, simulation_id: int, order_id: int) -> dict[str, Any]:
    """Cancel a pending order, before the clock moves past its day."""

    def work(db: Session, player: Player) -> dict[str, Any]:
        simulation = _simulation(db, player, simulation_id)
        try:
            order = orders.cancel_order(db, simulation, order_id)
        except (orders.OrderNotFoundError, orders.ChoiceError) as e:
            raise ToolError(str(e)) from e
        return portfolio_views.order_views(db, simulation, [order])[0].model_dump(mode="json")

    return await _call(ctx, work)


@server.tool()
async def list_orders(ctx: Context, simulation_id: int) -> dict[str, Any]:
    """Every order placed, oldest first: pending, filled (with its fill),
    unfilled or cancelled."""

    def work(db: Session, player: Player) -> dict[str, Any]:
        simulation = _simulation(db, player, simulation_id)
        views = portfolio_views.order_views(db, simulation, list(simulation.orders))
        return {"orders": [v.model_dump(mode="json") for v in views]}

    return await _call(ctx, work)


@server.tool()
async def list_transactions(ctx: Context, simulation_id: int) -> dict[str, Any]:
    """The Simulated Portfolio's Transactions: the capital's Deposit, then
    the fills, each with its Rationale."""

    def work(db: Session, player: Player) -> dict[str, Any]:
        simulation = _simulation(db, player, simulation_id)
        return {"transactions": [v.model_dump(mode="json") for v in portfolio_views.transaction_views(db, simulation)]}

    return await _call(ctx, work)


@server.tool()
async def get_portfolio(ctx: Context, simulation_id: int) -> dict[str, Any]:
    """The Simulated Portfolio on the Simulation Date: Holdings, Cash,
    Total Value, Gains, Performance Index and pending orders."""

    def work(db: Session, player: Player) -> dict[str, Any]:
        simulation = _simulation(db, player, simulation_id)
        try:
            return portfolio_views.portfolio_view(db, simulation).model_dump(mode="json")
        except PortfolioReplayError as e:
            raise _replay_error(simulation, e) from e

    return await _call(ctx, work)


@server.tool()
async def advance(
    ctx: Context,
    simulation_id: int,
    sessions: Annotated[
        int | None, Field(ge=1, le=400, description="Benchmark sessions to move: at least 5, unless fewer are left")
    ] = None,
    to_horizon: Annotated[bool, Field(description="Move to the Horizon, whatever is left")] = False,
) -> dict[str, Any]:
    """Move the Simulation Date forward, filling the pending orders at their
    next session's open. Never past the Horizon; reaching it ends the
    Simulation (`revealing`) and its Reveal is computed: read it with
    get_reveal."""
    if (sessions is None) == (not to_horizon):
        raise ToolError("Give either sessions or to_horizon")

    def work(db: Session, player: Player) -> dict[str, Any]:
        simulation = _simulation(db, player, simulation_id)
        moving = sessions
        try:
            if to_horizon:
                orders.ensure_active(simulation)
                moving = len(clock.sessions_to_horizon(db, simulation))
            simulation = clock.advance(db, simulation, moving)
        except orders.ChoiceError as e:
            raise ToolError(str(e)) from e
        except PortfolioReplayError as e:
            raise _replay_error(simulation, e) from e
        tasks.queue_simulation_radar(simulation.simulation_date, simulation.currency)
        if simulation.status is SimulationStatus.REVEALING:
            tasks.queue_simulation_reveal(simulation.id)
        return service.simulation_views(db, [simulation])[0].model_dump(mode="json")

    return await _call(ctx, work)


# --- The Reveal --------------------------------------------------------------


@server.tool()
async def get_reveal(ctx: Context, simulation_id: int) -> dict[str, Any]:
    """A finished Simulation's Reveal: its total return against the
    Benchmark, the equal-weight universe and the top instruments by Vigor,
    and everything it hid (instruments, dates, orders). Waits about 10 s for
    a pending one before answering `pending`."""

    def work(db: Session, player: Player) -> dict[str, Any]:
        simulation = _simulation(db, player, simulation_id)
        try:
            response = reveal.reveal_response(db, simulation)
        except reveal.NotRevealedError as e:
            raise ToolError(str(e)) from e
        if response.status == "pending":
            tasks.queue_simulation_reveal(simulation.id)
        return response.model_dump(mode="json")

    return await _waiting(ctx, work, lambda r: r["status"] == "pending")
