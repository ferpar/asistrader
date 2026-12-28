import { Decimal } from '../../shared/Decimal'
import type {
  CleanMomentum,
  TickerIndicators,
  SmaStructure,
  PriceChanges,
  LinearRegressionStructure,
  LinearRegressionResult,
  DatedClose,
  RsiIndicator,
  DivergenceSignal,
} from '../types'
import type { LiveMetrics } from '../../trade/types'
import type { RadarViewState } from '../filterSort'
import { DEFAULT_VIEW_STATE } from '../filterSort'

export function buildSmaStructure(overrides?: Partial<SmaStructure>): SmaStructure {
  return {
    sma5: 100,
    sma20: 98,
    sma50: 95,
    sma200: 90,
    structure: '01234',
    bullishScore: 10,
    ...overrides,
  }
}

export function buildPriceChanges(overrides?: Partial<PriceChanges>): PriceChanges {
  return {
    avgChange50d: 0.5,
    avgChangePct50d: 0.005,
    avgChange5d: 0.3,
    avgChangePct5d: 0.003,
    ...overrides,
  }
}

export function buildLinearRegressionResult(overrides?: Partial<LinearRegressionResult>): LinearRegressionResult {
  return {
    slope: 0.2,
    slopePct: 0.002,
    r2: 0.7,
    ...overrides,
  }
}

export function buildLinearRegression(overrides?: Partial<LinearRegressionStructure>): LinearRegressionStructure {
  return {
    lr20: buildLinearRegressionResult(),
    lr50: buildLinearRegressionResult(),
    lr200: buildLinearRegressionResult(),
    ...overrides,
  }
}

export function buildDivergenceSignal(overrides?: Partial<DivergenceSignal>): DivergenceSignal {
  return {
    pivots: [
      { index: 0, date: '2025-01-01', rsi: 75, price: 100 },
      { index: 20, date: '2025-02-01', rsi: 65, price: 110 },
    ],
    rsiSlope: -0.5,
    priceSlopePct: 0.005,
    touchCount: 2,
    strength: 'weak',
    ...overrides,
  }
}

export function buildRsiIndicator(overrides?: Partial<RsiIndicator>): RsiIndicator {
  return {
    series: [],
    latest: 55,
    pivots: { highs: [], lows: [] },
    divergence: { bearish: null, bullish: null },
    ...overrides,
  }
}

function defaultDatedCloses(): DatedClose[] {
  const out: DatedClose[] = []
  const start = new Date('2025-06-01')
  for (let i = 0; i < 60; i++) {
    const d = new Date(start)
    d.setDate(start.getDate() + i)
    out.push({ date: d.toISOString().slice(0, 10), close: 100 + i * 0.2 })
  }
  return out
}

/** A Clean Momentum with just its score, as the filters and sorts read it. */
export function buildCleanMomentum(score: number | null): CleanMomentum {
  const fit = { trend: null, r2: null }
  return { fit1m: fit, fit3m: fit, fit6m: fit, fit1y: fit, score }
}

export function buildTickerIndicators(overrides?: Partial<TickerIndicators>): TickerIndicators {
  return {
    symbol: 'AAPL',
    name: 'Apple Inc.',
    currentPrice: 100,
    sma: buildSmaStructure(),
    priceChanges: buildPriceChanges(),
    linearRegression: buildLinearRegression(),
    rsi: buildRsiIndicator(),
    momentum: { r1m: null, r3m: null, r6m: null, r1y: null, score: null },
    cleanMomentum: buildCleanMomentum(null),
    datedCloses: defaultDatedCloses(),
    error: null,
    ...overrides,
  }
}

export function buildLiveMetrics(overrides?: Partial<LiveMetrics>): LiveMetrics {
  return {
    currentPrice: Decimal.from(155),
    quoteAsOf: null,
    distanceToSL: Decimal.from(-0.25),
    distanceToTP: Decimal.from(0.25),
    distanceToPE: Decimal.from(0.01),
    unrealizedPnL: Decimal.from(50),
    unrealizedPnLPct: Decimal.from(0.05),
    ...overrides,
  }
}

export function buildViewState(overrides?: Partial<RadarViewState>): RadarViewState {
  return {
    ...DEFAULT_VIEW_STATE,
    ticker: { ...DEFAULT_VIEW_STATE.ticker, ...(overrides?.ticker ?? {}) },
    trade: { ...DEFAULT_VIEW_STATE.trade, ...(overrides?.trade ?? {}) },
    sort: { ...DEFAULT_VIEW_STATE.sort, ...(overrides?.sort ?? {}) },
    flatView: overrides?.flatView ?? DEFAULT_VIEW_STATE.flatView,
  }
}
