/**
 * What the Vigor parity fixture records per close series: every indicator the
 * backend's Vigor port (`backend/src/asistrader/services/vigor/indicators.py`)
 * reimplements, as the radar computes it, plus Screening's technical metrics
 * (`expected`); and the final Vigor the backend scores the series with
 * (`vigor`), which the frontend has no formula of its own for, under Vigor's
 * definition, which the fixture records once (`vigor_definition`).
 *
 * The fixture (`../__fixtures__/vigorParity.json`) is written from these by
 * `frontend/scripts/generateVigorParity.ts`, and checked by
 * `../__tests__/vigorParity.test.ts` here and by
 * `backend/tests/test_services/test_vigor_parity.py` against the port.
 */
import { buildTickerIndicators } from '../../radar/indicatorBuild'
import { annualizedTir, computeRsiSeries, findRsiPivots } from '../../radar/indicators'
import { technicalMetrics } from '../../screening/screeningScore'
import type { DivergenceStrength } from '../../radar/types'
import type { VigorMetricDTO } from '../mappers'

export interface ParityExpected {
  sma: { sma5: number | null; sma20: number | null; sma50: number | null; sma200: number | null }
  bullishScore: number | null
  avgChangePct5d: number | null
  avgChangePct50d: number | null
  slopePct: { lr20: number | null; lr50: number | null; lr200: number | null }
  annualizedTir: { lr20: number | null; lr50: number | null; lr200: number | null }
  rsiSeries: (number | null)[]
  rsiLatest: number | null
  pivots: { highs: number[]; lows: number[] }
  divergence: { bearish: DivergenceStrength | null; bullish: DivergenceStrength | null }
  technical: {
    avgAnnualizedTir: number | null
    bullishScore: number | null
    divergence: number | null
    rsiBand: number | null
    rsiLatest: number | null
    momentum: number | null
  }
}

/**
 * A series' final Vigor as the backend's `vigor_of_closes`
 * (`backend/src/asistrader/services/vigor/score.py`) computes it, named as
 * there (and as the API sends it): the 0–100 `score` (null when no metric can
 * be computed), each metric's part in display order, and the
 * `bounds_version` (`services/vigor/history.py`) it was computed under.
 */
export interface ParityVigor {
  score: number | null
  metrics: VigorMetricDTO[]
  bounds_version: string
}

type VigorMetricName = VigorMetricDTO['key']

/**
 * What Vigor is, as the backend writes it for the fixture
 * (`backend/src/asistrader/cli/vigor_parity.py`): the numbers and, in
 * `rules`, the formula in words, for readers who can't read the backend.
 */
export interface VigorDefinition {
  /** Display order. */
  metrics: VigorMetricName[]
  weights: Record<VigorMetricName, number>
  /** Normalised linearly, low → 0 and high → 1, clamped. */
  bounds: Record<VigorMetricName, { low: number; high: number }>
  window_days: number
  formula_version: number
  bounds_version: string
  /** The text `bounds_version` is the first 16 hex digits of the SHA-256 of. */
  bounds_version_input: string
  rules: Record<string, string>
}

export interface ParityCase {
  name: string
  closes: number[]
  expected: ParityExpected
  vigor: ParityVigor
}

export interface ParityFixture {
  note: string
  vigor_definition: VigorDefinition
  cases: ParityCase[]
}

/** The radar's indicators of `closes` (oldest first), as the fixture records them. */
export function parityExpected(closes: number[]): ParityExpected {
  const dated = closes.map((close, i) => ({ date: `d${i}`, close, adjClose: close }))
  const ind = buildTickerIndicators('X', dated, null)
  const lr = ind.linearRegression
  const series = computeRsiSeries(closes)
  const pivots = findRsiPivots(series, dated)
  return {
    sma: { sma5: ind.sma.sma5, sma20: ind.sma.sma20, sma50: ind.sma.sma50, sma200: ind.sma.sma200 },
    bullishScore: ind.sma.bullishScore,
    avgChangePct5d: ind.priceChanges.avgChangePct5d,
    avgChangePct50d: ind.priceChanges.avgChangePct50d,
    slopePct: { lr20: lr.lr20.slopePct, lr50: lr.lr50.slopePct, lr200: lr.lr200.slopePct },
    annualizedTir: {
      lr20: annualizedTir(lr.lr20.slopePct),
      lr50: annualizedTir(lr.lr50.slopePct),
      lr200: annualizedTir(lr.lr200.slopePct),
    },
    rsiSeries: series,
    rsiLatest: ind.rsi.latest,
    pivots: { highs: pivots.highs.map((p) => p.index), lows: pivots.lows.map((p) => p.index) },
    divergence: {
      bearish: ind.rsi.divergence.bearish?.strength ?? null,
      bullish: ind.rsi.divergence.bullish?.strength ?? null,
    },
    technical: technicalMetrics(ind),
  }
}
