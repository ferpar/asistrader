"""FastAPI application entry point."""

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import anyio.to_thread
from brotli_asgi import BrotliMiddleware
from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from asistrader.api.api_keys import router as api_keys_router
from asistrader.api.auth import router as auth_router
from asistrader.api.baskets import router as baskets_router
from asistrader.api.benchmarks import router as benchmarks_router
from asistrader.api.convictions import router as convictions_router
from asistrader.api.fund import router as fund_router
from asistrader.api.fx import router as fx_router
from asistrader.api.irr import router as irr_router
from asistrader.api.market_data import router as market_data_router
from asistrader.api.portfolios import router as portfolios_router
from asistrader.api.radar_presets import router as radar_presets_router
from asistrader.api.selection_rules import router as selection_rules_router
from asistrader.api.simulations import router as simulations_router
from asistrader.api.strategies import router as strategies_router
from asistrader.api.tickers import router as tickers_router
from asistrader.api.trades import router as trades_router
from asistrader.api.vigor import router as vigor_router
from asistrader.api.vigor_thresholds import router as vigor_thresholds_router
from asistrader.auth.dependencies import refuse_api_keys
from asistrader.db.database import MAX_OVERFLOW, POOL_SIZE
from asistrader.market_data.bars import BarsUnavailableError
from asistrader.market_data.fx import FxUnavailableError
from asistrader.market_data.instruments import InstrumentsUnavailableError
from asistrader.market_data.splits import SplitsUnavailableError
from asistrader.memory import MemoryWatchMiddleware
from asistrader.market_data import catch_up
from asistrader.mcp_server import endpoint as mcp
from asistrader.queue import app as queue_app

# ── Worker threadpool ──
#
# Every route here is a sync `def`, so each in-flight request occupies one
# thread from anyio's default pool. That pool defaults to 40, which is wrong
# for this app in two ways.
#
# First, it doesn't agree with the connection pool: 40 threads can each want a
# DB connection, but only POOL_SIZE + MAX_OVERFLOW exist. The excess piles up
# waiting on the pool — which is how a burst of slow requests turned into
# "QueuePool limit ... reached" on endpoints as ordinary as /me and /login.
# Keeping the thread limit below the connection limit means a request that
# holds a thread can always get a connection, so queueing happens at one known
# place instead of deadlocking on the scarcer resource.
#
# Second, threads multiply glibc's per-arena heap fragmentation (see
# MALLOC_ARENA_MAX in the Dockerfile) — fewer threads, less retained memory.
def _threadpool_size() -> int:
    try:
        return int(os.environ["WEB_THREADPOOL_SIZE"])
    except (KeyError, ValueError):
        # Comfortably under the connection ceiling, well above core count —
        # these threads are waiting on I/O, not computing.
        return max(8, POOL_SIZE + MAX_OVERFLOW - 6)


THREADPOOL_SIZE = _threadpool_size()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Size the worker threadpool. The limiter is per-event-loop, so this has
    to run inside the running loop rather than at import time.

    Then record which adapter serves Coverage, starting the one-off
    market-data catch-up in the background when Coverage has just switched
    back to Yahoo (`market_data.catch_up`, ADR 0005).

    Then open the job queue (ADR 0008), synchronously: the routes run in
    threads and defer their jobs from there (`tasks.queue_vigor_refresh`).

    Then run the MCP server at /mcp (#156)."""
    anyio.to_thread.current_default_thread_limiter().total_tokens = THREADPOOL_SIZE
    await anyio.to_thread.run_sync(catch_up.on_app_startup)
    await anyio.to_thread.run_sync(queue_app.open)
    try:
        async with mcp.endpoint.running():
            yield
    finally:
        await anyio.to_thread.run_sync(queue_app.close)


app = FastAPI(
    title="AsisTrader API",
    description="Trading operations management system API",
    version="0.1.0",
    lifespan=lifespan,
    # API keys reach only the endpoints that admit a Player (#151, ADR 0011).
    dependencies=[Depends(refuse_api_keys)],
)

# CORS configuration for frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://localhost:3001", "http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Compress responses (JSON compresses ~80-90%); skip tiny payloads not worth the CPU.
# Brotli beats gzip on JSON; gzip_fallback keeps clients that don't accept brotli working.
app.add_middleware(BrotliMiddleware, minimum_size=1000, gzip_fallback=True)

# Outermost, so the measurement spans compression and the whole response.
# See asistrader/memory.py.
app.add_middleware(MemoryWatchMiddleware)

app.include_router(auth_router)
app.include_router(api_keys_router)
app.include_router(fund_router)
app.include_router(trades_router)
app.include_router(tickers_router)
app.include_router(strategies_router)
app.include_router(market_data_router)
app.include_router(benchmarks_router)
app.include_router(fx_router)
app.include_router(irr_router)
app.include_router(radar_presets_router)
app.include_router(baskets_router)
app.include_router(portfolios_router)
app.include_router(convictions_router)
app.include_router(vigor_router)
app.include_router(vigor_thresholds_router)
app.include_router(simulations_router)
app.include_router(selection_rules_router)

# The MCP server for AI agents playing Simulations (#156, ADR 0011): a plain
# route outside FastAPI's dependencies, so it checks API keys itself (keys
# only, `simulation` scope).
app.router.add_route(mcp.PATH, mcp.endpoint, include_in_schema=False)


@app.exception_handler(InstrumentsUnavailableError)
@app.exception_handler(FxUnavailableError)
@app.exception_handler(BarsUnavailableError)
@app.exception_handler(SplitsUnavailableError)
def market_data_unavailable(
    _request: Request,
    exc: InstrumentsUnavailableError | FxUnavailableError | BarsUnavailableError | SplitsUnavailableError,
) -> JSONResponse:
    """A feature that needs Instrument facts (adding a ticker, a benchmark, a
    Buy of a new ticker...), FX rates (fund balance, IRR, Portfolio values),
    bars (the radar, Basket Indexes, Portfolio values, SL/TP detection) or
    Splits (Portfolio replay) while the market-data source is down fails on
    its own with a 503 that says so, rather than calling the symbol invalid
    or computing on missing data. There is no fallback to another source
    (ADR 0005)."""
    return JSONResponse(
        status_code=503,
        content={"detail": f"Market data is unavailable right now ({exc}). Try again later."},
    )


@app.get("/health")
def health_check() -> dict[str, str]:
    """Health check endpoint."""
    return {"status": "healthy"}
