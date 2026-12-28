/**
 * The one builder that turns dated closes into an indicator set. Used by the
 * IndicatorStore (ticker pipeline) and RadarStore (benchmark pipeline), and
 * meant for any other close series (Basket Index, Performance Index).
 */
import type { CleanMomentum, DatedClose, TickerIndicators, RsiIndicator, MomentumScore } from './types'
import {
  computeSmaStructure,
  computePriceChanges,
  computeLinearRegressionStructure,
  computeRsi,
  computeMomentum,
  computeCleanMomentum,
} from './indicators'

export const EMPTY_SMA = { sma5: null, sma20: null, sma50: null, sma200: null, structure: null, bullishScore: null }
export const EMPTY_CHANGES = { avgChange50d: null, avgChangePct50d: null, avgChange5d: null, avgChangePct5d: null }
const EMPTY_LR_RESULT = { slope: null, slopePct: null, r2: null }
export const EMPTY_LR = { lr20: EMPTY_LR_RESULT, lr50: EMPTY_LR_RESULT, lr200: EMPTY_LR_RESULT }
export const EMPTY_RSI: RsiIndicator = {
  series: [],
  latest: null,
  pivots: { highs: [], lows: [] },
  divergence: { bearish: null, bullish: null },
}
export const EMPTY_MOMENTUM: MomentumScore = { r1m: null, r3m: null, r6m: null, r1y: null, score: null }
const NO_FIT = { trend: null, r2: null }
export const EMPTY_CLEAN_MOMENTUM: CleanMomentum = {
  fit1m: NO_FIT,
  fit3m: NO_FIT,
  fit6m: NO_FIT,
  fit1y: NO_FIT,
  score: null,
}

/** Build one ticker's indicators from its dated closes (or an error). */
export function buildTickerIndicators(
  symbol: string,
  datedCloses: DatedClose[],
  error: string | null,
): TickerIndicators {
  if (error) {
    return {
      symbol,
      name: null,
      currentPrice: null,
      sma: EMPTY_SMA,
      priceChanges: EMPTY_CHANGES,
      linearRegression: EMPTY_LR,
      rsi: EMPTY_RSI,
      momentum: EMPTY_MOMENTUM,
      cleanMomentum: EMPTY_CLEAN_MOMENTUM,
      datedCloses: [],
      error,
    }
  }
  const closes = datedCloses.map((r) => r.close)
  if (closes.length === 0) {
    return {
      symbol,
      name: null,
      currentPrice: null,
      sma: EMPTY_SMA,
      priceChanges: EMPTY_CHANGES,
      linearRegression: EMPTY_LR,
      rsi: EMPTY_RSI,
      momentum: EMPTY_MOMENTUM,
      cleanMomentum: EMPTY_CLEAN_MOMENTUM,
      datedCloses: [],
      error: 'No price data available',
    }
  }
  const currentPrice = closes[closes.length - 1]
  const adjCloses = datedCloses.map((r) => r.adjClose)
  return {
    symbol,
    name: null,
    currentPrice,
    sma: computeSmaStructure(closes, currentPrice),
    priceChanges: computePriceChanges(closes),
    linearRegression: computeLinearRegressionStructure(closes),
    rsi: computeRsi(datedCloses),
    momentum: computeMomentum(adjCloses),
    cleanMomentum: computeCleanMomentum(adjCloses),
    datedCloses,
    error: null,
  }
}

/**
 * Indicators for a level series with one value per day — a Basket Index, a
 * price-index benchmark, later a Performance Index. Such a series is already
 * what measurement wants (a Basket Index is built from adjusted closes), so
 * each level is both the close and the adjusted close and the series gets the
 * full ticker indicator set, Momentum Score and Clean Momentum included. Days without a level
 * are dropped.
 */
export function buildIndexIndicators(
  key: string,
  points: { date: string; value: number | null }[],
  error: string | null,
): TickerIndicators {
  const datedCloses = points
    .filter((p): p is { date: string; value: number } => p.value !== null)
    .map((p) => ({ date: p.date, close: p.value, adjClose: p.value }))
  return buildTickerIndicators(key, datedCloses, error)
}
