"""The MCP server's tools (#156, ADR 0011): an AI agent plays Simulations.

Each tool is a thin call into the Simulation's services, as the REST
endpoints (`api/simulations.py`) are: no rule lives here. The Player is the
agent behind the request's API key, which the endpoint (`endpoint.py`)
authenticated and put on the request's scope (`API_KEY_SCOPE`). An agent
always plays Blind (`service.start_simulation` refuses it a Named
Simulation, and the tools refuse one), so what it reads names no
instrument, Benchmark, date or price level.

A Radar or a Reveal not stored yet is `pending`; the tools that need one
queue it again once (in case its job was lost, as the REST reads do) and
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
from sqlalchemy.orm import Session

from asistrader import tasks
from asistrader.auth.dependencies import Player
from asistrader.db.database import SessionLocal
from asistrader.market_data.bars import BarsUnavailableError
from asistrader.market_data.fx import FxUnavailableError
from asistrader.market_data.instruments import InstrumentsUnavailableError
from asistrader.market_data.splits import SplitsUnavailableError
from asistrader.models.db import ApiKey, Simulation, SimulationMode, SimulationOrderSide, SimulationStatus
from asistrader.models.schemas import SimulationCardSchema, advance_step_problem
from asistrader.services import radar_preset_service
from asistrader.services.portfolio_computation_service import PortfolioReplayError
from asistrader.simulation import (
    clock,
    closes,
    orders,
    portfolio_views,
    presentation,
    radar_rows,
    reveal,
    service,
    training_record as record,
)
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
#: About how many Benchmark sessions a month of Horizon has.
SESSIONS_PER_MONTH = 21

session_factory: Callable[[], Session] = SessionLocal

INSTRUCTIONS = """\
AsisTrader Simulations: you are placed on a hidden past date and choose
instruments from that day's Radar, with nothing after it visible. Always
Blind: instruments are aliases ("Instrument 17"), the Benchmark is
"Benchmark A", prices are rebased to 100 at the start of each card's window
and dates are hidden (sessions are counted instead). Start one with
start_simulation, read the Radar with get_radar (compact rows) and
get_card / get_bars (one card in full), place Buys (an amount of Cash) and
Sells (a fraction of a holding) with a Rationale, and advance the clock:
orders fill at the next session's open when the clock moves past their
day. At the Horizon the Simulation is scored against the Benchmark, the
equal-weight universe and the top instruments by Vigor (get_reveal), which
also discloses what was hidden."""

server = MCPServer(name="asistrader", title="AsisTrader Simulations", instructions=INSTRUCTIONS, log_level=None)

T = TypeVar("T")
Work = Callable[[Session, Player], T]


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
    """One of the agent's Simulations, which are Blind."""
    try:
        simulation = service.get_simulation(db, player, simulation_id)
    except service.SimulationNotFoundError as e:
        raise ToolError(str(e)) from e
    if not presentation.is_blind(simulation):
        raise ToolError("Agents play Blind Simulations only")
    return simulation


def _replay_error(simulation: Simulation, e: PortfolioReplayError) -> ToolError:
    return ToolError(presentation.replay_failure(simulation, e))


_UNAVAILABLE = (BarsUnavailableError, FxUnavailableError, InstrumentsUnavailableError, SplitsUnavailableError)


async def _call(ctx: Context, work: Work[T]) -> T:
    """`work` on a worker thread, in a session of its own, for the request's
    Player."""
    key_id = _api_key_id(ctx)

    def run() -> T:
        with _session() as db:
            try:
                return work(db, _player(db, key_id))
            except _UNAVAILABLE as e:
                raise ToolError("Market data is unavailable right now. Try again later.") from e

    return await anyio.to_thread.run_sync(run)


async def _waiting(ctx: Context, work: Work[T], pending: Callable[[T], bool], requeue: Work[object]) -> T:
    """`work`'s answer, read again until it isn't `pending` or
    `PENDING_WAIT_SECONDS` have passed. The first pending answer `requeue`s
    the job that stores it."""
    deadline = anyio.current_time() + PENDING_WAIT_SECONDS
    requeued = False
    while True:
        result = await _call(ctx, work)
        if not pending(result):
            return result
        if not requeued:
            await _call(ctx, requeue)
            requeued = True
        if anyio.current_time() + POLL_SECONDS > deadline:
            return result
        await anyio.sleep(POLL_SECONDS)


def _requeue_radar(simulation_id: int) -> Work[object]:
    def requeue(db: Session, player: Player) -> object:
        simulation = _simulation(db, player, simulation_id)
        return tasks.queue_simulation_radar(simulation.simulation_date, simulation.currency)

    return requeue


def _num(value: float | None, digits: int = 4) -> float | None:
    return None if value is None else round(value, digits)


def _view(db: Session, simulation: Simulation) -> dict[str, Any]:
    return service.simulation_views(db, [simulation])[0].model_dump(mode="json")


# --- Simulations -------------------------------------------------------------


@server.tool()
async def start_simulation(
    ctx: Context,
    horizon_months: Annotated[
        Literal[3, 6, 12], Field(description="How long the Simulation runs: about 21 sessions a month")
    ],
    currency: Annotated[str | None, Field(description="Every price and Cash is in it (default the user's)")] = None,
    capital: Annotated[float | None, Field(gt=0, description="Starting Cash (default 10,000)")] = None,
    fee: Annotated[float | None, Field(ge=0, lt=0.1, description="Fee per fill, a fraction (default 0.001)")] = None,
) -> dict[str, Any]:
    """Start a Blind Simulation on a random past date, against "Benchmark
    A". Its Radar is computed in the background: read it with get_radar."""

    def work(db: Session, player: Player) -> dict[str, Any]:
        settings = service.SimulationSettings(
            mode=SimulationMode.BLIND,
            horizon_months=horizon_months,
            currency=currency,
            capital=None if capital is None else Decimal(str(capital)),
            fee=None if fee is None else Decimal(str(fee)),
        )
        try:
            simulation = service.start_simulation(db, player, settings)
        except service.SimulationError as e:
            raise ToolError(str(e)) from e
        tasks.queue_simulation_radar(simulation.simulation_date, simulation.currency)
        return _view(db, simulation)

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
    `sessions_elapsed` since the start; whether its Radar is ready."""

    def work(db: Session, player: Player) -> dict[str, Any]:
        return _view(db, _simulation(db, player, simulation_id))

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
    "clean_momentum",
    "avg_change_pct_5d",
    "avg_change_pct_50d",
)

ROWS_HELP = """\
Each row is one instrument, in `columns` order:
- id: the alias to use in the other tools;
- close: the last close, rebased (100 = the first close of the card's ~400-day window);
- sma_structure: price and its SMAs ranked highest first, as digits: 0 = price, 1 = SMA5, 2 = SMA20, \
3 = SMA50, 4 = SMA200. "01234" is a perfect uptrend, "43210" a perfect downtrend; starting with 0 \
(price on top) counts as bullish, with 4 as bearish, anything else mixed. Null under 200 sessions;
- lr50_slope_pct, lr200_slope_pct: the slope of the least-squares line through the last 50 / 200 closes, \
per session, as a fraction of the window's mean price (0.002 = +0.2% a session);
- lr50_r2: how well that 50-session line fits (0 to 1);
- rsi: RSI(14), 0 to 100 (70+ overbought, 30- oversold);
- divergence: the RSI divergence lines on the card: "bullish" (price lower lows, RSI higher lows), \
"bearish" (price higher highs, RSI lower highs), "bullish+bearish", or null (get_card has the lines);
- momentum: the Momentum Score, 0.35 x 1-month + 0.30 x 3-month + 0.20 x 6-month + 0.15 x 12-month \
return (21/63/126/252 sessions, dividends included), a fraction: 0.1 = +10%;
- clean_momentum: Clean Momentum, the same windows and weights on each window's trend line (through the \
log of the closes) times its R², so a steady climb scores above a sudden jump. A ranking score, not a \
return (get_card has each window's trend and R²);
- avg_change_pct_5d, avg_change_pct_50d: the average daily change over 5 / 50 sessions, a fraction."""


GET_RADAR = f"""\
The Simulation Date's Radar as compact rows, filtered and sorted by a Radar Preset and/or inline \
filters (inline ones override the Preset's; "any" or leaving one out doesn't filter). `matched` \
counts every instrument that passes, `rows` holds the first `limit`, and `benchmark` is Benchmark A's \
row (never filtered). `ignored_trade_settings` lists the Preset's settings about Trades, which don't \
apply here. Waits about 10 s for a pending Radar before answering `pending`.

{ROWS_HELP}"""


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
        _num(card.clean_momentum.score if card.clean_momentum else None, 3),
        _num(card.price_changes.avg_change_pct_5d),
        _num(card.price_changes.avg_change_pct_50d),
    ]


@server.tool()
async def list_radar_presets(ctx: Context) -> dict[str, Any]:
    """Your saved Radar Presets, to filter and sort get_radar by (its
    `preset_id`). Their settings about Trades don't apply in a
    Simulation."""

    def work(db: Session, player: Player) -> dict[str, Any]:
        presets = radar_preset_service.get_user_presets(db, player.user.id)
        return {"presets": [{"id": p.id, "name": p.name, "config": p.config} for p in presets]}

    return await _call(ctx, work)


@server.tool(description=GET_RADAR)
async def get_radar(
    ctx: Context,
    simulation_id: int,
    preset_id: Annotated[int | None, Field(description="A Radar Preset (list_radar_presets) to start from")] = None,
    structure: Annotated[
        StructureFilter | None,
        Field(
            description='SMA structure (see sma_structure): "stacked" (price > SMA5 > SMA20 > SMA50 > SMA200), '
            '"bullish" (price above every SMA), '
            '"bearish" (the 200-session SMA on top), "mixed", or "any"'
        ),
    ] = None,
    trend_sign: Annotated[
        TrendSignFilter | None,
        Field(
            description='Sign of the 50-session regression slope: "up" or "down"; '
            '"allUp": the 20, 50 and 200-session slopes all rising'
        ),
    ] = None,
    momentum: Annotated[
        MomentumFilter | None, Field(description='Sign of the Momentum Score: "positive" or "negative"')
    ] = None,
    rsi_zone: Annotated[
        RsiZoneFilter | None,
        Field(description='RSI(14): "overbought" (70+), "oversold" (30-), "neutral" (between)'),
    ] = None,
    divergence: Annotated[
        DivergenceFilter | None,
        Field(description='RSI divergence: "present" (either), "bullish", "bearish", "none"'),
    ] = None,
    search: Annotated[str | None, Field(description='Part of an alias, e.g. "Instrument 1"')] = None,
    sort_key: Annotated[
        Literal["symbol", "lrSlope50", "momentum", "cleanMomentum", "rsi", "divergenceStrength"] | None,
        Field(
            description='"symbol": by alias (the default); "lrSlope50": the 50-session regression slope, rebased '
            '(per session, in rebased price); "momentum": the Momentum Score; "cleanMomentum": Clean Momentum; "rsi": RSI(14); '
            '"divergenceStrength": the strongest divergence line\'s touch count. Empty values sort last.'
        ),
    ] = None,
    sort_dir: Annotated[
        SortDir | None, Field(description='"asc" or "desc" (default: asc for symbol, desc for the others)')
    ] = None,
    limit: Annotated[int, Field(ge=1, le=MAX_ROWS, description="The most rows to return")] = 20,
) -> dict[str, Any]:
    """The Simulation Date's Radar as compact rows (`GET_RADAR`)."""
    inline = radar_rows.InlineFilters(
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
            preset = radar_preset_service.get_user_preset(db, player.user.id, preset_id)
            if preset is None:
                raise ToolError(f"Radar Preset {preset_id} not found")
            base = preset.config
        picked = radar_rows.preset_radar(db, simulation, radar_rows.preset_config(base, inline))
        return {
            "simulation_id": simulation.id,
            "status": picked.status,
            "sessions_elapsed": picked.sessions_elapsed,
            "instruments_on_radar": picked.total,
            "matched": len(picked.rows),
            "ignored_trade_settings": picked.ignored_trade_settings,
            "columns": list(ROW_COLUMNS),
            "rows": [compact_row(card) for card in picked.rows[:limit]],
            "benchmark": compact_row(picked.benchmark) if picked.benchmark else None,
        }

    return await _waiting(ctx, work, lambda r: r["status"] == "pending", _requeue_radar(simulation_id))


@server.tool()
async def get_card(
    ctx: Context,
    simulation_id: int,
    alias: Annotated[str, Field(description='A card id from get_radar: "Instrument 17", or "Benchmark A"')],
) -> dict[str, Any]:
    """One card of the Simulation Date's Radar in full: SMAs, regressions,
    average changes, Momentum and Clean Momentum, and RSI(14) with its series (the Benchmark's
    last 253 sessions, oldest first), pivots and divergence lines (each
    pivot's `session_offset` counts sessions back from the last close).
    Prices are rebased. Waits about 10 s for a pending Radar."""

    def work(db: Session, player: Player) -> dict[str, Any]:
        simulation = _simulation(db, player, simulation_id)
        response = service.radar_response(db, simulation)
        if response.status == "pending":
            return {"simulation_id": simulation.id, "status": "pending", "card": None}
        cards = [*response.instruments, *([response.benchmark] if response.benchmark else [])]
        try:
            card = closes.find_card({c.id: c for c in cards}, alias)
        except closes.UnknownCardError as e:
            raise ToolError(str(e)) from e
        return {"simulation_id": simulation.id, "status": "ready", "card": card.model_dump(mode="json")}

    return await _waiting(ctx, work, lambda r: r["status"] == "pending", _requeue_radar(simulation_id))


@server.tool()
async def get_bars(
    ctx: Context,
    simulation_id: int,
    alias: Annotated[str, Field(description='A card id from get_radar: "Instrument 17", or "Benchmark A"')],
    days: Annotated[int, Field(ge=1, le=closes.MAX_SESSIONS, description="How many sessions back")] = 60,
) -> dict[str, Any]:
    """A card's closes over its last `days` sessions, oldest first, rebased
    like its card (the last is the card's last close). Sessions are the
    Benchmark's; a close carries over a session the instrument didn't
    trade. Waits about 10 s for a pending Radar."""

    def work(db: Session, player: Player) -> dict[str, Any]:
        simulation = _simulation(db, player, simulation_id)
        try:
            found = closes.card_closes(db, simulation, alias, days)
        except closes.UnknownCardError as e:
            raise ToolError(str(e)) from e
        if found is None:
            return {"simulation_id": simulation.id, "status": "pending", "id": alias, "closes": []}
        return {
            "simulation_id": simulation.id,
            "status": "ready",
            "id": found.id,
            "first_session_offset": 1 - len(found.closes),
            "closes": [_num(c) for c in found.closes],
        }

    return await _waiting(ctx, work, lambda r: r["status"] == "pending", _requeue_radar(simulation_id))


# --- Choices and the clock ---------------------------------------------------


def _order(simulation_id: int, request: orders.OrderRequest) -> Work[dict[str, Any]]:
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
    """Buy an instrument with `amount` of Cash (at most the Cash the pending
    Buys leave) on the Simulation Date. The order is pending (cancel_order
    can cancel it) until the clock moves past the day, then fills at the
    next session's open, in fractional units."""
    request = orders.OrderRequest(
        side=SimulationOrderSide.BUY, instrument=alias, amount=Decimal(str(amount)), rationale=rationale
    )
    return await _call(ctx, _order(simulation_id, request))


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
    return await _call(ctx, _order(simulation_id, request))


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
        int | None,
        Field(ge=1, le=400, description="Benchmark sessions to move: at least 5, unless fewer are left"),
    ] = None,
    to_horizon: Annotated[
        bool, Field(description="Move straight to the Horizon instead, ending the Simulation")
    ] = False,
) -> dict[str, Any]:
    """Move the Simulation Date forward by `sessions` Benchmark sessions
    (at least 5 a step; a Horizon month is about 21 sessions), filling the
    pending orders at their next session's open. You aren't told how many
    sessions are left: a step past the Horizon is refused, so near the end
    move fewer, or use `to_horizon`, which moves to the Horizon at once.
    Reaching the Horizon ends the Simulation (`revealing`: no more choices)
    and its Reveal is computed: read it with get_reveal."""
    problem = advance_step_problem(sessions, to_horizon)
    if problem:
        raise ToolError(problem)

    def work(db: Session, player: Player) -> dict[str, Any]:
        simulation = _simulation(db, player, simulation_id)
        try:
            if to_horizon:
                simulation = clock.advance_to_horizon(db, simulation)
            else:
                simulation = clock.advance(db, simulation, sessions)
        except orders.ChoiceError as e:
            raise ToolError(str(e)) from e
        except PortfolioReplayError as e:
            raise _replay_error(simulation, e) from e
        tasks.queue_simulation_radar(simulation.simulation_date, simulation.currency)
        if simulation.status is SimulationStatus.REVEALING:
            tasks.queue_simulation_reveal(simulation.id)
        return _view(db, simulation)

    return await _call(ctx, work)


# --- The Reveal --------------------------------------------------------------


@server.tool()
async def get_reveal(ctx: Context, simulation_id: int) -> dict[str, Any]:
    """A finished Simulation's Reveal: its total return against the
    Benchmark, the equal-weight universe and the top instruments by Vigor,
    and everything it hid (instruments, dates, orders). Refused before the
    Horizon. Waits about 10 s for a pending one before answering
    `pending`."""

    def work(db: Session, player: Player) -> dict[str, Any]:
        simulation = _simulation(db, player, simulation_id)
        try:
            return reveal.reveal_response(db, simulation).model_dump(mode="json")
        except reveal.NotRevealedError as e:
            raise ToolError(str(e)) from e

    def requeue(db: Session, player: Player) -> object:
        return tasks.queue_simulation_reveal(_simulation(db, player, simulation_id).id)

    return await _waiting(ctx, work, lambda r: r["status"] == "pending", requeue)


@server.tool()
async def training_record(ctx: Context) -> dict[str, Any]:
    """Your Training Record: your finished Simulations' Reveals, grouped by
    Horizon and by scoring method, with how often and by how much you beat
    each baseline (Benchmark, equal-weight universe, top N by Vigor). A
    Reveal that couldn't be computed is listed but not counted. Only your
    own record."""

    def work(db: Session, player: Player) -> dict[str, Any]:
        return record.training_record(db, player).model_dump(mode="json")

    return await _call(ctx, work)
