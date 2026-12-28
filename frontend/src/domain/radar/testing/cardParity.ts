/**
 * What the parity fixture records of a Radar card: the card the Radar draws
 * for a dated series cut off at a day, minus anything about Trades, in the
 * shape the backend's simulation engine returns it
 * (`backend/src/asistrader/simulation/engine/cards.py`, camelCased).
 *
 * The fixture (`../__fixtures__/cardParity.json`) is written from these by
 * `frontend/scripts/generateVigorParity.ts`, and checked
 * by `../__tests__/cardParity.test.ts` here and by
 * `backend/tests/test_simulation/test_card_parity.py` against the engine.
 */
import { buildTickerIndicators } from '../indicatorBuild'
import { buildBenchmarkIndicators } from '../RadarStore'
import { annualizedTir, computeSmaProportions } from '../indicators'
import { lastClose } from '../lastClose'
import { INDICATOR_WINDOW_DAYS } from '../../shared/marketDataWindow'
import type {
  CleanMomentum,
  LinearRegressionResult,
  MomentumScore,
  PriceChanges,
  RsiIndicator,
  SmaProportion,
  SmaStructure,
  TickerIndicators,
} from '../types'

export interface CardParityInput {
  /** Instrument cards carry a Momentum Score and Clean Momentum; Benchmark cards don't. */
  kind: 'instrument' | 'benchmark'
  symbol: string
  /** YYYY-MM-DD, ascending, one per close. */
  dates: string[]
  closes: number[]
  adjCloses: (number | null)[]
  /** The day the card stands on: only closes on or before it count. */
  asOf: string
}

export interface CardLinearRegression extends LinearRegressionResult {
  annualizedTir: number | null
}

export interface RadarCardExpected {
  symbol: string
  lastClose: { close: number; date: string } | null
  sma: SmaStructure
  smaProportions: SmaProportion[]
  priceChanges: PriceChanges
  linearRegression: { lr20: CardLinearRegression; lr50: CardLinearRegression; lr200: CardLinearRegression }
  rsi: RsiIndicator
  momentum: MomentumScore | null
  cleanMomentum: CleanMomentum | null
  error: string | null
}

export interface CardParityCase {
  name: string
  input: CardParityInput
  expected: RadarCardExpected
}

export interface CardParityFixture {
  note: string
  cards: CardParityCase[]
}

/** `day` minus `days` calendar days, both YYYY-MM-DD. */
function daysBefore(day: string, days: number): string {
  const d = new Date(`${day}T00:00:00Z`)
  d.setUTCDate(d.getUTCDate() - days)
  return d.toISOString().slice(0, 10)
}

const withTir = (lr: LinearRegressionResult): CardLinearRegression => ({
  ...lr,
  annualizedTir: annualizedTir(lr.slopePct),
})

/**
 * The indicators the Radar would have had on `asOf`: its pipeline (ticker or
 * Benchmark) over the closes in its indicator window ending that day.
 */
export function cardIndicators(input: CardParityInput): TickerIndicators {
  const start = daysBefore(input.asOf, INDICATOR_WINDOW_DAYS)
  const rows = input.dates
    .map((date, i) => ({ date, close: input.closes[i], adjClose: input.adjCloses[i] }))
    .filter((r) => r.date >= start && r.date <= input.asOf)
  return input.kind === 'instrument'
    ? buildTickerIndicators(input.symbol, rows, null)
    : buildBenchmarkIndicators(input.symbol, rows, null)
}

/** The card the Radar would have drawn on `asOf` (see {@link cardIndicators}). */
export function radarCardExpected(input: CardParityInput): RadarCardExpected {
  const ind = cardIndicators(input)
  const lr = ind.linearRegression
  return {
    symbol: ind.symbol,
    lastClose: lastClose(ind.datedCloses),
    sma: ind.sma,
    smaProportions: computeSmaProportions(ind.currentPrice, ind.sma),
    priceChanges: ind.priceChanges,
    linearRegression: { lr20: withTir(lr.lr20), lr50: withTir(lr.lr50), lr200: withTir(lr.lr200) },
    rsi: ind.rsi,
    momentum: input.kind === 'instrument' ? ind.momentum : null,
    cleanMomentum: input.kind === 'instrument' ? ind.cleanMomentum : null,
    error: ind.error,
  }
}
