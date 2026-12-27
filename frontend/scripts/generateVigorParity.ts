/**
 * Writes the Vigor parity fixture: deterministic close series and what the
 * radar's TypeScript computes from them (`src/domain/vigor/testing/parity.ts`).
 * The backend's port of those indicators is checked against it
 * (`backend/tests/test_services/test_vigor_parity.py`), and so is this side
 * (`src/domain/vigor/__tests__/vigorParity.test.ts`).
 *
 * Each case also records its final Vigor, which only the backend computes
 * (`vigor_of_closes` in `backend/src/asistrader/services/vigor/score.py`;
 * the frontend shows the API's): this script runs
 * `python -m asistrader.cli.vigor_parity` on this checkout's `backend/src`
 * for it. The backend checks it within 1e-9; this side checks it was scored
 * from exactly the metrics the radar computes.
 *
 * It also writes the Radar card parity fixture
 * (`src/domain/radar/__fixtures__/cardParity.json`): whole Radar cards on
 * dated series cut off at a day (`src/domain/radar/testing/cardParity.ts`),
 * which the backend's simulation engine must reproduce
 * (`backend/tests/test_simulation/test_card_parity.py`; this side:
 * `src/domain/radar/__tests__/cardParity.test.ts`).
 *
 * And the Radar Preset parity fixture
 * (`src/domain/radar/__fixtures__/presetParity.json`): a universe of cards on
 * one day and the rows the Radar shows under each of a set of Preset configs
 * (`src/domain/radar/testing/presetParity.ts`), which the engine's Preset
 * filters and sorts must reproduce
 * (`backend/tests/test_simulation/test_preset_parity.py`; this side:
 * `src/domain/radar/__tests__/presetParity.test.ts`).
 *
 * Rerun from `frontend/` after changing an indicator Vigor uses, Vigor's
 * formula or its bounds, with a Python that has the backend's dependencies
 * (`PYTHON`, default `python3`):
 *
 *     PYTHON=../.venv/bin/python npx vite-node scripts/generateVigorParity.ts
 *
 * After an indicator change, make the backend agree and rerun: until then the
 * final Vigor is scored from the backend's old metrics, and this side's test
 * says so.
 *
 * Outside `src/`, so the type-check (which has no Node types) skips it.
 */
import { execFileSync } from 'node:child_process'
import { writeFileSync } from 'node:fs'
import { delimiter } from 'node:path'
import { fileURLToPath } from 'node:url'
import {
  parityExpected,
  type ParityCase,
  type ParityFixture,
  type ParityVigor,
} from '../src/domain/vigor/testing/parity'
import {
  radarCardExpected,
  type CardParityCase,
  type CardParityFixture,
  type CardParityInput,
} from '../src/domain/radar/testing/cardParity'
import {
  presetIndicators,
  presetRowsExpected,
  type PresetParityCard,
  type PresetParityFixture,
} from '../src/domain/radar/testing/presetParity'

const OUT = fileURLToPath(new URL('../src/domain/vigor/__fixtures__/vigorParity.json', import.meta.url))
const CARDS_OUT = fileURLToPath(new URL('../src/domain/radar/__fixtures__/cardParity.json', import.meta.url))
const PRESETS_OUT = fileURLToPath(new URL('../src/domain/radar/__fixtures__/presetParity.json', import.meta.url))
const BACKEND_SRC = fileURLToPath(new URL('../../backend/src', import.meta.url))

/**
 * Each series' final Vigor from the backend's `vigor_of_closes`, run on this
 * checkout's `backend/src` (ahead of any installed copy) by `$PYTHON`.
 */
function backendVigor(series: number[][]): ParityVigor[] {
  const python = process.env.PYTHON ?? 'python3'
  const pythonPath = [BACKEND_SRC, process.env.PYTHONPATH].filter(Boolean).join(delimiter)
  let out: string
  try {
    out = execFileSync(python, ['-m', 'asistrader.cli.vigor_parity'], {
      input: JSON.stringify(series),
      env: { ...process.env, PYTHONPATH: pythonPath },
      encoding: 'utf8',
      stdio: ['pipe', 'pipe', 'inherit'],
      maxBuffer: 64 * 1024 * 1024,
    })
  } catch (e) {
    throw new Error(
      `Scoring the cases' Vigor needs a Python with the backend's dependencies; set PYTHON (tried ${python}): ${(e as Error).message}`,
    )
  }
  const vigors = JSON.parse(out) as ParityVigor[]
  if (vigors.length !== series.length) throw new Error(`asked for ${series.length} Vigors, got ${vigors.length}`)
  return vigors
}

/** Seeded PRNG (mulberry32), so the fixture is reproducible. */
function rng(seed: number): () => number {
  let a = seed >>> 0
  return () => {
    a = (a + 0x6d2b79f5) >>> 0
    let t = a
    t = Math.imul(t ^ (t >>> 15), t | 1)
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61)
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

const round4 = (v: number) => Math.round(v * 10000) / 10000

/** A random walk of `n` closes from 100 with daily `drift` and `vol`. */
function walk(seed: number, n: number, drift: number, vol: number): number[] {
  const next = rng(seed)
  const out: number[] = []
  let price = 100
  for (let i = 0; i < n; i++) {
    price *= 1 + drift + vol * (next() * 2 - 1)
    out.push(round4(price))
  }
  return out
}

/** A trend with a swing whose amplitude fades, the shape divergences come from. */
function fadingSwing(n: number, drift: number, period: number): number[] {
  return Array.from({ length: n }, (_, i) =>
    round4(100 * (1 + drift) ** i * (1 + (0.08 * (n - i)) / n * Math.sin((2 * Math.PI * i) / period))),
  )
}

const cases: Omit<ParityCase, 'vigor'>[] = []
const add = (name: string, closes: number[]) => cases.push({ name, closes, expected: parityExpected(closes) })

add('empty', [])
add('one close', [100])
add('flat', Array.from({ length: 260 }, () => 100))
add('short: no RSI', walk(1, 14, 0, 0.02))
add('short: RSI, no SMA20', walk(2, 16, 0, 0.02))
add('short: no SMA200', walk(3, 120, 0.001, 0.02))
add('zero close', [0, 0, 1, 2, 1.5, 0, 3, 2.5, 2, 2.2, 2.4, 2.1, 2.6, 2.8, 3, 2.9, 3.1, 3.3, 3.2, 3.5, 3.4])
add('steady uptrend', walk(4, 275, 0.002, 0.01))
add('steady downtrend', walk(5, 275, -0.002, 0.01))
add('rising, fading swing', fadingSwing(275, 0.001, 30))
add('falling, fading swing', fadingSwing(275, -0.001, 30))

// Random walks until every divergence strength, bearish and bullish, shows up.
const wanted = new Set(['bearish:weak', 'bearish:moderate', 'bearish:strong', 'bullish:weak', 'bullish:moderate', 'bullish:strong'])
for (let seed = 100; seed < 5000 && wanted.size > 0; seed++) {
  const closes = walk(seed, 275, 0.0003, 0.025)
  const { divergence } = parityExpected(closes)
  const found = [
    divergence.bearish && `bearish:${divergence.bearish}`,
    divergence.bullish && `bullish:${divergence.bullish}`,
  ].filter((k): k is string => !!k && wanted.has(k))
  if (found.length === 0) continue
  for (const k of found) wanted.delete(k)
  add(`random walk ${seed} (${found.join(', ')})`, closes)
}
if (wanted.size > 0) throw new Error(`no series found for ${[...wanted].join(', ')}`)

// Each case's final Vigor, from the backend.
const vigors = backendVigor(cases.map((c) => c.closes))

// --- Radar cards ------------------------------------------------------------

/** `n` weekdays from 2023-01-02, as YYYY-MM-DD. */
function weekdays(n: number): string[] {
  const out: string[] = []
  const d = new Date('2023-01-02T00:00:00Z')
  while (out.length < n) {
    const day = d.getUTCDay()
    if (day !== 0 && day !== 6) out.push(d.toISOString().slice(0, 10))
    d.setUTCDate(d.getUTCDate() + 1)
  }
  return out
}

/** Adjusted closes below the raw ones, by a factor that shrinks into the past (dividends). */
const adjusted = (closes: number[]): (number | null)[] =>
  closes.map((c, i) => round4(c * (0.9 + (0.1 * (i + 1)) / closes.length)))

const cards: CardParityCase[] = []
const addCard = (name: string, input: CardParityInput) =>
  cards.push({ name, input, expected: radarCardExpected(input) })

/** A card on the last day of `closes`, dated as weekdays. */
const cardOn = (kind: CardParityInput['kind'], closes: number[], asOfIndex = closes.length - 1) => {
  const dates = weekdays(closes.length)
  return {
    kind,
    symbol: kind === 'instrument' ? 'ACME' : '^IDX',
    dates,
    closes,
    adjCloses: adjusted(closes),
    asOf: dates[asOfIndex] ?? '2023-01-02',
  }
}

// Every series above as an instrument's card, so each divergence shows up on a card too.
for (const c of cases) addCard(`instrument: ${c.name}`, cardOn('instrument', c.closes))

addCard('benchmark: steady uptrend', cardOn('benchmark', walk(4, 275, 0.002, 0.01)))
addCard('benchmark: rising, fading swing', cardOn('benchmark', fadingSwing(275, 0.001, 30)))
addCard('benchmark: one close', cardOn('benchmark', [100]))
addCard('benchmark: empty', cardOn('benchmark', []))

// Cut off at a day: the later closes don't count, nor those before the window.
{
  const long = walk(6, 420, 0.0005, 0.02)
  addCard('instrument: cut off mid-series, window drops the oldest', cardOn('instrument', long, 380))
  addCard('benchmark: cut off mid-series, window drops the oldest', cardOn('benchmark', long, 380))
  const base = cardOn('instrument', long, 300)
  // A Saturday: the card stands on the Friday before.
  const friday = base.dates.findIndex((d, i) => i > 300 && new Date(`${d}T00:00:00Z`).getUTCDay() === 5)
  const saturday = new Date(`${base.dates[friday]}T00:00:00Z`)
  saturday.setUTCDate(saturday.getUTCDate() + 1)
  addCard('instrument: on a weekend', { ...base, asOf: saturday.toISOString().slice(0, 10) })
  addCard('instrument: before the first close', { ...base, asOf: '2022-12-30' })
}

// Momentum Score edge cases on the adjusted closes.
{
  const closes = walk(7, 275, 0.001, 0.015)
  const base = cardOn('instrument', closes)
  const last = closes.length - 1
  const gaps = [...base.adjCloses]
  gaps[last - 21] = null
  addCard('instrument: adjusted close missing at 1M', { ...base, adjCloses: gaps })
  const zero = [...base.adjCloses]
  zero[last - 63] = 0
  addCard('instrument: adjusted close zero at 3M', { ...base, adjCloses: zero })
  const unfilled = [...base.adjCloses]
  unfilled[last] = null
  addCard('instrument: latest adjusted close unfilled', { ...base, adjCloses: unfilled })
  addCard('instrument: under a year (no score)', cardOn('instrument', closes.slice(0, 200)))
}

// --- Radar Presets -----------------------------------------------------------

// A universe of instrument cards on one day, each series ending on it: every
// filter value picks some of them, and some tie on every sort key.
const presetCards: PresetParityCard[] = []
{
  const DAYS = weekdays(420)
  const asOf = DAYS[DAYS.length - 1]
  const card = (symbol: string, name: string | null, closes: number[]): PresetParityCard => ({
    name,
    input: {
      kind: 'instrument',
      symbol,
      dates: DAYS.slice(DAYS.length - closes.length),
      closes,
      adjCloses: adjusted(closes),
      asOf,
    },
  })
  const flat = Array.from({ length: 260 }, () => 100)
  const divergent = cases.filter((c) => c.name.startsWith('random walk')).map((c) => c.closes)
  presetCards.push(
    card('SWING', 'Swing Holdings', fadingSwing(275, 0.001, 30)),
    card('FLAT.B', 'Flat Line B', flat),
    card('BUST', 'Bust Industries', walk(5, 275, -0.002, 0.01)),
    card('GONE', 'Gone Away', []),
    card('^FLAT', null, flat),
    card('SAG.MC', 'Sag Iberica', fadingSwing(275, -0.001, 30)),
    card('TINY', 'Tiny Things', walk(1, 14, 0, 0.02)),
    card('ACME', 'Acme Corporation', walk(4, 275, 0.002, 0.01)),
    card('YOUNG', 'Young Co', walk(7, 150, 0.001, 0.015)),
    card('FLAT', 'Flat Line', flat),
    card('EURUSD=X', null, walk(6, 420, 0.0005, 0.02)),
    ...divergent.map((closes, i) =>
      card(['BRK-B', '0700.HK', 'RW', 'RW2', 'RW-3', 'RW.4'][i] ?? `RW${i}`, `Random Walk ${i}`, closes),
    ),
  )
}

const presetConfigs: [string, unknown][] = [
  ['no config (the defaults)', {}],
  ['null config', null],
  ['not an object', 'bullish'],
  ['symbol descending', { sort: { key: 'symbol', dir: 'desc' } }],
  ...(['lrSlope50', 'momentum', 'rsi', 'divergenceStrength'] as const).flatMap((key): [string, unknown][] => [
    [`${key} descending`, { sort: { key, dir: 'desc' } }],
    [`${key} ascending`, { sort: { key, dir: 'asc' } }],
  ]),
  ['sort without a direction takes the key default', { sort: { key: 'rsi' } }],
  ['sort with an invalid direction takes the key default', { sort: { key: 'momentum', dir: 'up' } }],
  ...(['bullish', 'bearish', 'mixed'] as const).map((v): [string, unknown] => [`structure ${v}`, { ticker: { structure: v } }]),
  ...(['up', 'down'] as const).map((v): [string, unknown] => [`trend ${v}`, { ticker: { trendSign: v } }]),
  ...(['positive', 'negative'] as const).map((v): [string, unknown] => [`momentum ${v}`, { ticker: { momentum: v } }]),
  ...(['overbought', 'oversold', 'neutral'] as const).map((v): [string, unknown] => [`RSI ${v}`, { ticker: { rsiZone: v } }]),
  ...(['present', 'bullish', 'bearish', 'none'] as const).map((v): [string, unknown] => [
    `divergence ${v}`,
    { ticker: { divergence: v } },
  ]),
  ['hide errored', { ticker: { hideErrored: true } }],
  ['search by name', { ticker: { search: 'line' } }],
  ['search by symbol, trimmed', { ticker: { search: ' flat. ' } }],
  ['search matching nothing', { ticker: { search: 'zzz' } }],
  [
    'filters combined, sorted',
    { ticker: { structure: 'bullish', trendSign: 'up', hideErrored: true }, sort: { key: 'momentum', dir: 'asc' } },
  ],
  [
    'invalid values fall back',
    { ticker: { structure: 'sideways', rsiZone: 70, hideErrored: 'yes' }, sort: { key: 'nope', dir: 'up' } },
  ],
  ['unknown settings are ignored', { ticker: { colour: 'red' }, zoom: 3, sort: { key: 'constructor' } }],
  [
    'trade filters and the flat view are ignored',
    {
      ticker: { activity: 'hasOpen', divergence: 'present' },
      trade: { status: 'open', pnlSign: 'winning', drift: 'behind', proximity: { target: 'sl', withinPct: 10 } },
      flatView: true,
      sort: { key: 'rsi', dir: 'asc' },
    },
  ],
  ...(
    [
      'activeCount',
      'closestToSL',
      'closestToTP',
      'closestToPE',
      'biggestWinner',
      'biggestLoser',
      'worstDriftToTP',
      'oldestOpenAge',
      'oldestPlanAge',
      'convergence',
    ] as const
  ).map((key): [string, unknown] => [
    `trade sort ${key} falls back to the default`,
    // Against the key's default direction, and with a filter so the rows aren't the universe.
    { sort: { key, dir: key === 'closestToPE' || key === 'biggestLoser' ? 'desc' : 'asc' }, ticker: { hideErrored: true } },
  ]),
]

const presetIndicatorsOnDay = presetIndicators(presetCards)
const presets = presetConfigs.map(([name, config]) => ({
  name,
  config,
  expected: presetRowsExpected(config, presetIndicatorsOnDay),
}))

const NOTE = 'Generated by frontend/scripts/generateVigorParity.ts from the radar indicators; do not edit by hand.'
const VIGOR_NOTE =
  'Generated by frontend/scripts/generateVigorParity.ts; do not edit by hand. Each case: `closes`, oldest first; ' +
  '`expected`, the radar indicators and Screening technical metrics as the TypeScript computes them ' +
  '(frontend/src/domain/vigor/testing/parity.ts); `vigor`, the final Vigor as the backend computes it ' +
  '(`vigor_of_closes`, backend/src/asistrader/services/vigor/score.py, run through backend/src/asistrader/cli/vigor_parity.py), ' +
  'named as there. `vigor.score` is the 0-100 Vigor, null when no metric can be computed. `vigor.metrics` are its ' +
  'components in display order (trend_rate, bullish, divergence, rsi_band, change), each with its raw `value` ' +
  '(null when it cannot be computed), its 0-1 `normalized` score through the fixed BOUNDS (clamped), its nominal ' +
  '`weight` (WEIGHTS) and its `contribution`, the points of the score it adds once the weights of the present ' +
  'metrics are renormalised (the contributions sum to the score). `vigor.bounds_version` is the version of the ' +
  'bounds, weights, window and formula it was computed under (`bounds_version()`, ' +
  'backend/src/asistrader/services/vigor/history.py). Numbers are doubles in their shortest round-trip form, whole ' +
  'ones written without a decimal point. The backend matches `expected` and `vigor` within 1e-9.'
const fixture: ParityFixture = { note: VIGOR_NOTE, cases: cases.map((c, i) => ({ ...c, vigor: vigors[i] })) }
writeFileSync(OUT, JSON.stringify(fixture, null, 1) + '\n')
console.log(`${cases.length} cases → ${OUT}`)
const cardFixture: CardParityFixture = { note: NOTE, cards }
writeFileSync(CARDS_OUT, JSON.stringify(cardFixture, null, 1) + '\n')
console.log(`${cards.length} cards → ${CARDS_OUT}`)
const presetFixture: PresetParityFixture = { note: NOTE, cards: presetCards, presets }
writeFileSync(PRESETS_OUT, JSON.stringify(presetFixture, null, 1) + '\n')
console.log(`${presets.length} presets on ${presetCards.length} cards → ${PRESETS_OUT}`)
