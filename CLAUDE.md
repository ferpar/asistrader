# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What is this project?

AsisTrader is a trading operations management system (migrated from Excel). It tracks trades through their lifecycle: plan → open → close, with support for layered exit levels (multiple SL/TP targets at different price levels with percentage-based position sizing).

## Commands

### Backend (from `backend/`)
```bash
uv pip install -e ".[dev]"          # Install dependencies
uvicorn asistrader.main:app --reload # Dev server (port 8000)
pytest                               # Run all tests
pytest tests/test_services/test_trade_service.py -k "test_name"  # Single test
alembic upgrade head                 # Run migrations
alembic revision --autogenerate -m "description"  # Create migration
```

### Frontend (from `frontend/`)
```bash
npm install        # Install dependencies
npm run dev        # Dev server (Vite, port 5173)
npm test           # Run tests (Vitest, watch mode)
npm run build      # Type-check + build
npm run check-types # TypeScript check only
```

### Database
```bash
docker-compose -f docker-compose.dev.yml up -d  # Start PostgreSQL
python scripts/seed_data.py                       # Seed sample data
```

## Architecture

### Backend (`backend/src/asistrader/`)
- **FastAPI** app with routers in `api/` (trades, tickers, strategies, market_data, auth)
- **SQLAlchemy** models in `models/db.py`, **Pydantic** schemas in `models/schemas.py`
- **Services** layer (`services/`) contains business logic — API routes delegate to services
- **Market-data port** (`market_data/`, ADR 0005): market data is read through per-capability ports, each with a Yahoo and a fake adapter picked by `MARKET_DATA_<CAPABILITY>_ADAPTER` at startup. Each capability is a package with `port.py` (value types + `Protocol`, re-exported from its `__init__`) and adapters that subclass the port. Every capability also has a `service` adapter (`market_data/<capability>/service.py`): a client for the market-data service (Tickbase's `/v1` API, ADR 0004) through `market_data/service_client.py`, which needs `MARKET_DATA_URL` and `MARKET_DATA_APP_KEY` (checked at startup); there is no fallback to Yahoo, and a feature that needs Instrument facts, FX rates, bars or Splits during an outage gets a 503 (`InstrumentsUnavailableError`, `FxUnavailableError`, `BarsUnavailableError`, `SplitsUnavailableError`, handled in `main.py`). Service FX, Bars and Splits track what Tickbase reports untracked and read it again once. Service Coverage maps Tickbase's `ready`/`not_found` to ok and a `queued` Symbol to an error (`stored` is always 0), refreshes the `tickers` facts copy of what it tracked (`ticker_service.refresh_instruments`), and keeps a per-process tracked set (`coverage/service.py`) so syncs skip what Tickbase already tracks. **Coverage must follow Bars** (ADR 0005): startup fails if `MARKET_DATA_COVERAGE_ADAPTER` differs from `MARKET_DATA_BARS_ADAPTER` (`MarketDataConfig.check`). Read facts through `ticker_service.read_instrument`/`lookup_instrument`, which refresh the `tickers` table's copy of them (ADR 0004). Behind it: Quotes, Instruments, FX, Bars, Splits and Coverage, reached as `market_data.<capability>(db)` or `Depends(market_data.get_<capability>)`. Every sync goes through Coverage: `market_data.coverage(db).track(symbols, currencies, since)` (or `services/coverage_service.py`, which summarises the report in the sync endpoints' shape). The **Yahoo adapter** is each capability's `market_data/<capability>/yahoo.py` (reads its tables) plus `market_data/yahoo_sync/` (the yfinance sync, restatement and maintenance: `history` fetches, `finished_bars`, `tickers`, `benchmarks`, `fx`, `unfinished_bars`), which `YahooCoverage` runs. Yahoo-only maintenance calls `yahoo_sync` explicitly: the market-data endpoints' fetch/extend/force-refresh (`api/market_data.py`) and the CLIs (`cli/`). **Architecture rule** (`tests/test_architecture.py`, in the normal suite): outside the Yahoo adapter nothing imports yfinance, names a `finance.yahoo.com` URL, or references the `MarketData`/`TickerSplit`/`FxRate`/`BenchmarkMarketData` models (their `.market_data` relationships or table names in raw SQL count too; `models/db.py` may define them), and only `market_data/`, `cli/` and `api/market_data.py` may import the Yahoo adapter's modules. Contract tests in `tests/test_market_data/` run against every adapter. Service adapters are tested against a stubbed Tickbase (`tests/test_market_data/tickbase_stub.py`). Tests get an empty `FakeQuotes` and `FakeInstruments` by default (`fake_quotes`, `fake_instruments` fixtures) and yfinance fails unless mocked (`yfinance_unreachable`); `fake_fx` and `fake_coverage` are opt-in, and Bars, Splits and Coverage use the test database through the Yahoo adapter
- **Auth**: JWT-based (access + refresh tokens) in `auth/` module, dependency injection via `auth/dependencies.py`
- Tests use in-memory SQLite via `conftest.py` fixtures (`db_session`, `client`, `auth_headers`)

### Frontend (`frontend/src/`)
- **Domain-driven** structure: each domain (`trade/`, `ticker/`, `strategy/`, `marketData/`) has its own repository interface, HTTP implementation, types, and mappers
- **Repository pattern**: `ITradeRepository` interface → `HttpTradeRepository` implementation. Mappers convert API DTOs to domain types (handling `snake_case` → `camelCase`)
- **Stores**: `TradeStore` and `TickerStore` manage state using `@legendapp/state` (observable state)
- **LiveMetricsStore**: fetches live prices and computes real-time P&L metrics
- **Container pattern**: `AppContainer` wires up all repositories and stores, provided via React context (`ContainerContext`)
- **Decimal handling**: `big.js` via `domain/shared/Decimal.ts` for precise financial calculations
- **Styling**: CSS Modules (`.module.css` files co-located with components)

### Key domain concepts
- **Trade lifecycle**: plan → open → close. Trades have exit levels (SL/TP) that can be simple (one SL + one TP) or layered (multiple TP levels with `units_pct` allocations)
- **ExitLevel**: each level has `level_type` (sl/tp), `price`, `units_pct` (0-1), `order_index`, `status` (pending/hit/cancelled), and optional `move_sl_to_breakeven`
- **SL/TP detection** (`sltp_detection_service.py`): compares market data against exit levels to auto-detect hits; supports both long and short trades
- **Trade.stop_loss/take_profit** are computed properties on the SQLAlchemy model, derived from exit_levels (not stored columns)

## Agent skills

### Issue tracker

Issues and specs are tracked in GitHub Issues on `ferpar/asistrader` via the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

Default vocabulary: `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: root `GLOSSARY.md` plus `docs/adr/`. See `docs/agents/domain.md`.
