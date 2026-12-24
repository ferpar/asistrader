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
- **Market-data port** (`market_data/`, ADR 0005): market data is read through per-capability ports, each with a Yahoo and a fake adapter picked by `MARKET_DATA_<CAPABILITY>_ADAPTER` at startup. Each capability is a package with `port.py` (value types + `Protocol`, re-exported from its `__init__`) and adapters that subclass the port. Every capability also has a `service` adapter (`market_data/<capability>/service.py`): a client for the market-data service (Tickbase's `/v1` API, ADR 0004) through `market_data/service_client.py`, which needs `MARKET_DATA_URL` and `MARKET_DATA_APP_KEY` (checked at startup); there is no fallback to Yahoo, and a feature that needs Instrument facts, FX rates, bars or Splits during an outage gets a 503 (`InstrumentsUnavailableError`, `FxUnavailableError`, `BarsUnavailableError`, `SplitsUnavailableError`, handled in `main.py`). Service FX, Bars and Splits track what Tickbase reports untracked and read it again once. Service Coverage maps Tickbase's `ready`/`not_found` to ok and a `queued` Symbol to an error (`stored` is always 0), refreshes the `tickers` facts copy of what it tracked (`ticker_service.refresh_instruments`), and keeps a per-process tracked set (`coverage/service.py`) so syncs skip what Tickbase already tracks; Tickbase's 429 is reported as throttled (`ServiceRateLimitedError`). **Coverage and Splits must follow Bars** (ADR 0005): startup fails if `MARKET_DATA_COVERAGE_ADAPTER` or `MARKET_DATA_SPLITS_ADAPTER` differs from `MARKET_DATA_BARS_ADAPTER` (`MarketDataConfig.check`), so Bars, Splits and Coverage switch together. Read facts through `ticker_service.read_instrument`/`lookup_instrument`, which refresh the `tickers` table's copy of them (ADR 0004). Behind it: Quotes, Instruments, FX, Bars, Splits and Coverage, reached as `market_data.<capability>(db)` or `Depends(market_data.get_<capability>)`. Every sync goes through Coverage: `market_data.coverage(db).track(symbols, currencies, since)` (or `services/coverage_service.py`, which summarises the report in the sync endpoints' shape). The **Yahoo adapter** is each capability's `market_data/<capability>/yahoo.py` (reads its tables) plus `market_data/yahoo_sync/` (the yfinance sync, restatement and maintenance: `history` fetches, `finished_bars`, `tickers`, `benchmarks`, `fx`, `unfinished_bars`), which `YahooCoverage` runs. Yahoo-only maintenance calls `yahoo_sync` explicitly: the market-data endpoints' fetch/extend/force-refresh (`api/market_data.py`) and the CLIs (`cli/`). **Architecture rule** (`tests/test_architecture.py`, in the normal suite): outside the Yahoo adapter nothing imports yfinance, names a `finance.yahoo.com` URL, or references the `MarketData`/`TickerSplit`/`FxRate`/`BenchmarkMarketData` models (their `.market_data` relationships or table names in raw SQL count too; `models/db.py` may define them), and only `market_data/`, `cli/` and `api/market_data.py` may import the Yahoo adapter's modules. AsisTrader's market-data tables are never dropped and nothing writes them outside Yahoo mode, so every startup records the Coverage adapter (`market_data_state`) and a startup in Yahoo mode after another mode runs one catch-up (`market_data/catch_up.py`): a background thread tracks every ticker, benchmark and FX currency from its first stored day, in chunks of 5 with 5 s pauses, restating on a new Split or dividend (ADR 0002); a restart resumes it, a first start or Yahoo→Yahoo restart owes none, and logins never run it. When the source rate-limits (Coverage reports `TrackStatus.throttled`; Yahoo's `YFRateLimitError`), it stops before that chunk and waits with exponential backoff (5 min doubling, capped at 2 h, by consecutive throttles; reset after a clean chunk), then resumes in the same thread, and a startup during the wait waits too. Symbols it couldn't bring up to date don't stop it, but a pass leaving more than max(5, 10%) behind starts over after the same backoff, finishing anyway after 3 passes. `market_data_state` keeps its failures, last error, waits and counters; `GET /api/market-data/catch-up` (any logged-in user) reports them. Follow it in the logs: `Market-data catch-up: ...` lines (chunk n/m, failures, waits, finished). Contract tests in `tests/test_market_data/` run against every adapter. Service adapters are tested against a stubbed Tickbase (`tests/test_market_data/tickbase_stub.py`). Tests get an empty `FakeQuotes` and `FakeInstruments` by default (`fake_quotes`, `fake_instruments` fixtures) and yfinance fails unless mocked (`yfinance_unreachable`); `fake_fx` and `fake_coverage` are opt-in, and Bars, Splits and Coverage use the test database through the Yahoo adapter
- **Vigor history** (ADR 0006, `services/vigor/history.py`): every instrument's, Benchmark's, Basket's and Portfolio's daily Vigor stored in `vigor_series`/`vigor_snapshots` as a stored view (bars, Basket members and Transactions stay the source). Written only by the worker (ADR 0008): every hour (`tasks.refresh_vigor_history`, the same refresh as `python -m asistrader.cli.vigor_history`, which stays for manual runs; `rebuild` regenerates it), and after a write that changes a series' inputs (Basket create/copy/import, member add/remove, Portfolio create, Transaction create/edit/delete/import), whose route calls `tasks.queue_vigor_refresh` after the commit for just those series (never failing the write). A series is recomputed in full when the fingerprint of its inputs or the version of Vigor's bounds changes. The BCR/TTRR read endpoints (`/api/vigor/history/...`) **never compute**: they serve what is stored, a series not computed yet is `pending`. Snapshots must equal the live `series_vigor` of their day
- **Simulation engine** (ADR 0011, `simulation/engine/`): pure computation over market data for Simulations and Backtests, built to be extractable as a separate service. Today it computes past-date Radar cards (`cards.radar_card(s)`: the Radar's 400-calendar-day window ending on the date, nothing after it) and applies a Radar Preset to them (`presets.preset_rows(config, cards, names)`: the stored config merged onto the defaults as `presetConfig.ts` does, then the Radar's filters and sort; trade-related filters, the flat view and trade sort keys are ignored, a trade sort key falling back to symbol ascending, the Radar's order for it without Trades, while a dropped trade filter passes everything; the result reports the dropped settings in `ignored_trade_settings`. In a Blind Simulation, relabel cards with aliases and pass no real names first). Its indicators (`engine/indicators.py`) are the Radar's, ported from the frontend; Vigor's Screening metrics import them, never the reverse. Shared fixtures hold it to the frontend (`frontend/src/domain/radar/__fixtures__/cardParity.json` and `presetParity.json`, and Vigor's `vigorParity.json`; `scripts/generateVigorParity.ts` regenerates them all). **Rule** (`tests/test_engine_architecture.py`, normal suite): the engine imports no AsisTrader code but itself and the `market_data.bars`/`fx`/`splits` ports (the `market_data` root and adapters are out, even imported by name); everything else comes in as plain data. **Known limitation**: importing a port runs `market_data/__init__.py`, so at runtime the engine still loads FastAPI, SQLAlchemy, the DB module, the models and yfinance; extracting it needs the ports out of that package first
- **Job queue** (ADR 0008): procrastinate on AsisTrader's Postgres (psycopg 3 for its connector; SQLAlchemy stays on psycopg2). App in `queue.py`, tasks in `tasks.py`; the `worker` compose service runs `procrastinate --app=asistrader.queue.app worker --queues=default,builtin` and `simulation-worker` the same with `--queues=simulation` (run them locally the same way from `backend/`; without `--queues` one worker takes every queue). The API opens the queue synchronously in its lifespan. Its schema comes from procrastinate's bundled Alembic branch, merged by migration 039 so there is one head (`tests/test_migrations/test_alembic_heads.py`; a procrastinate upgrade with new revisions needs a new merge revision). Tests use procrastinate's `InMemoryConnector` (autouse `queue_connector` fixture: deferred jobs land in `queue_connector.jobs`), and tasks run in the test database
- **Simulations** (#153, ADR 0011, `simulation/service.py`, `radar_store.py`, `presentation.py`, `api/simulations.py`): a Player (`get_player`: the user or a `simulation` key) starts one with settings fixed at start (Blind/Named, Horizon 3/6/12 months, Benchmark, currency, capital, fee, a random start date with enough of the universe eligible; Named may choose it). A Radar is the engine's cards (`engine/radar.py`: eligible universe + every Benchmark, converted to one currency, later Splits undone) stored per (day, currency) in `simulation_radars` and shared; only the `compute_simulation_radar` job on the `simulation` queue writes it (its own compose service, `simulation-worker`; the default worker runs `--queues=default,builtin`), queued after a start commits. Reads never compute: not stored yet is `pending`. `presentation.py` is a pure mapping; `service.py` reads (and assigns Blind aliases, the only write a read makes). Blind presentation: aliases ("Instrument 17", shuffled, stored in `simulation_instruments`), prices rebased to 100 against a base fixed per Simulation, no names/currency/Market/Exchange, no dates, and every card's RSI series and pivots on the Benchmark's last 253 sessions (same length everywhere). Two session counts, never calendar days: a Simulation's `sessions_elapsed` (Benchmark sessions since the start) and a card's `session_offset` (sessions back from its last close). Nothing after the Simulation Date may leave the server (`tests/test_simulation/test_simulations_api.py`, `test_simulation_choices.py`). **Choices and clock** (#154, `simulation/simulated_portfolio.py`, `orders.py`, `clock.py`, `portfolio_views.py`): each Simulation has a Simulated Portfolio (`portfolios.simulated`), kept apart from the user's: Portfolio lists and endpoints, the Vigor history, auto-sync and the backfill's currencies skip it, and its replay has no Implicit Funding. Buys and Sells are orders, pending until `clock.advance` moves past their day; then each fills at its instrument's next session's open or is closed `unfilled` (never later). Blind trades fractional units shown on the rebased basis, so no price level leaks; Blind error messages stay generic. Reaching the Horizon sets status `revealing` (#155)
- **Auth**: JWT-based (access + refresh tokens) in `auth/` module, dependency injection via `auth/dependencies.py`. **API keys** (#151, `api_keys`, `services/api_key_service.py`): an agent's named, hashed, revocable key, sent as `Authorization: Bearer ast_...`; scope `simulation` only. Keys are default-denied: the app-wide `refuse_api_keys` dependency refuses a key (403) on every endpoint that doesn't depend on `get_player`, which returns the `Player` (the user, or the user's key) and is for Simulation endpoints only. `get_current_user` refuses keys too, so key management (`/api/api-keys`) needs a session. `tests/test_api/test_api_keys.py` walks every route with a key
- Tests use in-memory SQLite via `conftest.py` fixtures (`db_session`, `client`, `auth_headers`)

### Frontend (`frontend/src/`)
- **Domain-driven** structure: each domain (`trade/`, `ticker/`, `strategy/`, `marketData/`) has its own repository interface, HTTP implementation, types, and mappers
- **Repository pattern**: `ITradeRepository` interface → `HttpTradeRepository` implementation. Mappers convert API DTOs to domain types (handling `snake_case` → `camelCase`)
- **Stores**: `TradeStore` and `TickerStore` manage state using `@legendapp/state` (observable state)
- **LiveMetricsStore**: fetches Quotes for the active Trades' tickers only and computes real-time P&L metrics. Nothing quotes the whole universe: Radar shows each instrument's Last Close from the stored bars (ADR 0010)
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
