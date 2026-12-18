# Deployment notes

AsisTrader is deployed with Coolify from `docker-compose.yml`. The backend
container runs the migrations and seeds on every start (see its `command`),
so a deploy needs nothing more, except for the scheduled tasks below.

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

## Scheduled tasks

AsisTrader has no scheduler of its own. Jobs that must run on a clock are
CLI commands, run by Coolify's **Scheduled Tasks** on the AsisTrader
resource (Resource → Scheduled Tasks → Add).

### Vigor history (nightly)

Writes yesterday's Vigor for every instrument, Benchmark, Basket and
Portfolio into the Vigor history (ADR 0006), which BCR and TTRR read.

| Field | Value |
|---|---|
| Name | `vigor-history` |
| Command | `python -m asistrader.cli.vigor_history` |
| Container | `backend` |
| Frequency | `30 6 * * *` (06:30 UTC every day) |

**Timing.** It must run after Tickbase's Nightly Run, which starts at 05:00
UTC and stores the sessions that finished the day before. 06:30 leaves it
time to finish. The cron expression is in the server's timezone; if the
server isn't on UTC, shift it. A run that starts before Tickbase has stored a
session still works: every run also recomputes the last week, so a session
stored late is picked up by the next night's run.

**What a run does.** It brings every series up to yesterday:

- a new series (a new Basket, a new Portfolio, an instrument first tracked)
  is backfilled for a year;
- a series whose inputs changed (a Basket's members, a Portfolio's
  Transactions, an instrument's history loaded further back) or whose
  snapshots were computed with other Vigor bounds is recomputed in full;
- every other series gets its new days, plus the last week recomputed;
- series of deleted Baskets, Portfolios and instruments are dropped.

**Running it twice** in a day is harmless: each day of each series is
rewritten, never duplicated. It can be run by hand at any time (Coolify's
terminal on the `backend` container, or the task's "Execute now").

**Cost.** On the dev database (87 tickers, 2 Benchmarks, 12 Baskets,
1 Portfolio) the first run, a full one-year backfill of 102 series (about
26,000 rows), takes about 6 s and 130 MB. A nightly run takes 1–2 s.

**Exit status.** 1 when market data is unavailable (Tickbase down in
service mode); the next night retries. A Portfolio whose Transactions can't
be replayed is reported as skipped and doesn't fail the run.

The read endpoints (`GET /api/vigor/history/baskets`,
`GET /api/vigor/history/portfolios/{id}`) bring the series they rank up to
date themselves before reading, so a missed night, or an edit since the last
run, never shows stale snapshots; the nightly task keeps those requests
cheap.

### Rebuilding the Vigor history

```bash
python -m asistrader.cli.vigor_history rebuild                    # every series
python -m asistrader.cli.vigor_history rebuild basket:3 instrument:AAPL
python -m asistrader.cli.vigor_history rebuild --since 2025-01-01  # further back
```

Regenerates snapshots from the sources over the range each series already
has. Run it after repairing bars (a gap filled, a bad Split corrected:
changes the nightly run doesn't detect).

### Recalibrating Vigor's bounds

Vigor's bounds (`backend/src/asistrader/services/vigor/score.py`, `BOUNDS`)
are frozen constants. To recalibrate them on production bars:

1. Run `python -m asistrader.cli.calibrate_vigor --samples 12` in the
   `backend` container. It changes nothing and prints a `BOUNDS` block.
2. Commit that block to `score.py`, with the command and date in its
   comment, and deploy.
3. Run `python -m asistrader.cli.vigor_history rebuild`.

Step 3 isn't strictly needed: every series records the version of the bounds
it was computed with, so the next nightly run, or the first read of a
series, recomputes it under the new bounds anyway. Running the rebuild
straight after the deploy just does it at once.
