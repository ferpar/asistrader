# Deployment notes

AsisTrader is deployed with Coolify from `docker-compose.yml`. The backend
container runs the migrations (AsisTrader's and the job queue's) and seeds on
every start (see its `command`), and the `worker` and `simulation-worker`
containers run the background jobs, so a deploy needs nothing more.

## Market data

Production reads all market data from Tickbase (ADR 0004, ADR 0005). Every
capability uses its `service` adapter; the `yahoo` defaults in
`docker-compose.yml` apply only when a variable is unset. Set on the
AsisTrader resource in Coolify:

| Variable | Value |
|---|---|
| `MARKET_DATA_QUOTES_ADAPTER` | `service` |
| `MARKET_DATA_INSTRUMENTS_ADAPTER` | `service` |
| `MARKET_DATA_FX_ADAPTER` | `service` |
| `MARKET_DATA_BARS_ADAPTER` | `service` |
| `MARKET_DATA_SPLITS_ADAPTER` | `service` |
| `MARKET_DATA_COVERAGE_ADAPTER` | `service` |
| `MARKET_DATA_URL` | Tickbase's public HTTPS domain |
| `MARKET_DATA_APP_KEY` | AsisTrader's app key on Tickbase (a Coolify secret) |

Bars, Splits and Coverage must switch together, or the app refuses to
start. The cutover (#38) switched Quotes and Instruments, then FX, then
Bars, Splits and Coverage, checking each in the app.

**Rollback.** Set the six adapters back to `yahoo` and redeploy. The first
start in Yahoo mode runs the catch-up sync (`GET /api/market-data/catch-up`
reports its progress) to fill AsisTrader's own market-data tables. The
rollback path is covered by tests but was not rehearsed in production.

## Background jobs (the worker)

Jobs that run on a clock, or that a write queues, run in the `worker`
service (ADR 0008): the backend's image running
`procrastinate --app=asistrader.queue.app worker --queues=default,builtin`,
one job at a time, on a queue kept in AsisTrader's own Postgres (the
`procrastinate_*` tables). No schedule lives in Coolify: it is in
`backend/src/asistrader/tasks.py`.

The Simulations' jobs (ADR 0011) run on the `simulation` queue, in the
`simulation-worker` service (`... worker --queues=simulation`), so a
Player's step never waits behind the hourly Vigor refresh. It costs one more
container with the backend's memory footprint.

The worker starts once the backend is healthy (the backend applies the
queue's migrations). Its healthcheck, `procrastinate
--app=asistrader.queue.app healthchecks`, checks its database connection and
the queue's tables.

| Job | When | What |
|---|---|---|
| `refresh_vigor_history` | every hour, `15 * * * *` (UTC) | the Vigor history refresh of every series |
| `refresh_vigor_series` | queued by a write | the Vigor history refresh of the series it changed |
| `retry_stalled_jobs` | every 10 minutes | re-queues jobs left running by a worker that died |
| `prune_finished_jobs` | 03:30 UTC daily | deletes finished jobs older than a week |
| `compute_simulation_radar` | queued by a Simulation's start (or a read of its pending Radar) | a past date's Radar in one currency, on the `simulation` queue |

**Following it.** The worker's logs (Coolify → the AsisTrader resource →
`worker` → Logs) show each job starting and ending, and each refresh's
summary: `Vigor history through <day>: n series computed in full, m
extended, r rows written, p pruned (s)`. Failed jobs stay in
`procrastinate_jobs` with `status = 'failed'`:

```sql
select id, task_name, args, status, attempts, scheduled_at
from procrastinate_jobs order by id desc limit 20;
```

### Vigor history

The Vigor history (ADR 0006), which BCR and TTRR read, is written only by the
worker:

- **every hour**, every instrument, Benchmark, Basket and Portfolio is
  brought up to yesterday. Hourly is cheap when nothing changed, and it picks
  up Tickbase's Nightly Run (05:00 UTC) whenever it finishes, without
  depending on its timing;
- **after a write** that changes a series' inputs (a Basket created, copied
  or imported, a member added or removed, a Portfolio created, a Transaction
  recorded, edited, deleted or imported), a refresh of just that series, and
  of the instruments the Transaction trades, is queued once the write
  commits. If it can't be queued, the write still succeeds (the error is
  logged) and the hourly run catches up.

**What a refresh does.**

- a new series (a new Basket, a new Portfolio, an instrument first tracked)
  is backfilled for a year;
- a series whose inputs changed (a Basket's members, a Portfolio's
  Transactions, an instrument's history loaded further back) or whose
  snapshots were computed with other Vigor bounds is recomputed in full;
- the hourly run gives every other series its new days, plus the last week
  recomputed, so a session stored late is picked up;
- the hourly run drops the series of deleted Baskets, Portfolios and
  instruments.

**Reads never compute.** `GET /api/vigor/history/baskets` and
`GET /api/vigor/history/portfolios/{id}` serve what is stored. A series the
worker hasn't computed yet comes back `pending: true`, with no Vigor or rank;
a series whose inputs changed keeps its stored days until its refresh runs
(usually seconds after the write).

**Running a refresh now.** In the `worker` (or `backend`) container, queue
the hourly job:

```bash
procrastinate --app=asistrader.queue.app defer asistrader.tasks.refresh_vigor_history '{}'
```

or run the refresh in that shell, outside the queue:
`python -m asistrader.cli.vigor_history`. Both are safe at any time: each
day of each series is rewritten, never duplicated.

**Cost.** On the dev database (87 tickers, 2 Benchmarks, 12 Baskets,
1 Portfolio) the first run, a full one-year backfill of 102 series (about
26,000 rows), takes about 6 s and 130 MB. A run with nothing changed takes
1–2 s.

**Failures.** When market data is unavailable (Tickbase down in service
mode) the hourly job fails and the next hour retries; a series refresh
retries with backoff for about 23 minutes. A Portfolio whose Transactions
can't be replayed is logged as skipped and doesn't fail the job.

### Rebuilding the Vigor history

```bash
python -m asistrader.cli.vigor_history rebuild                    # every series
python -m asistrader.cli.vigor_history rebuild basket:3 instrument:AAPL
python -m asistrader.cli.vigor_history rebuild --since 2025-01-01  # further back
```

Regenerates snapshots from the sources over the range each series already
has. Run it (in the `worker` or `backend` container) after repairing bars (a
gap filled, a bad Split corrected: changes the hourly run doesn't detect).

### Recalibrating Vigor's bounds

Vigor's bounds (`backend/src/asistrader/services/vigor/score.py`, `BOUNDS`)
are frozen constants. To recalibrate them on production bars:

1. Run `python -m asistrader.cli.calibrate_vigor --samples 12` in the
   `backend` container. It changes nothing and prints a `BOUNDS` block.
2. Commit that block to `score.py`, with the command and date in its
   comment, and deploy.
3. Run `python -m asistrader.cli.vigor_history rebuild`.

Step 3 isn't strictly needed: every series records the version of the bounds
it was computed with, so the next hourly run recomputes it under the new
bounds anyway. Running the rebuild straight after the deploy just does it at
once.
