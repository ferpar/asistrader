/**
 * Vigor (GLOSSARY): an absolute 0–100 score of a price series' technical
 * picture, computed by the backend from bars (ADR 0006). The same five metrics
 * as Screening's technical family, each normalised through fixed bounds, so a
 * given Vigor means the same in every table. Any price series can carry one: an
 * instrument today, a Basket Index or Benchmark next.
 */

export type VigorMetricKey = 'trendRate' | 'bullish' | 'divergence' | 'rsiBand' | 'change'

export interface VigorMetric {
  key: VigorMetricKey
  /** The raw metric; null when the history is too short for it. */
  value: number | null
  /** 0–1 through the metric's fixed bounds, clamped. */
  normalized: number | null
  /** Nominal weight (0.30, 0.25, …). */
  weight: number
  /** Points of the Vigor it adds once the present metrics' weights are renormalised. */
  contribution: number | null
}

export interface Vigor {
  /** 0–100; null when no metric can be computed. */
  score: number | null
  /** ISO date of the last close it was measured on. */
  asOf: string | null
  /** The breakdown, in display order; the contributions sum to the score. */
  metrics: VigorMetric[]
}
