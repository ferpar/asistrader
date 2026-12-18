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

/** What a ranked Vigor history series is: a Basket, a Benchmark or a Holding's instrument. */
export type VigorSeriesKind = 'basket' | 'benchmark' | 'instrument'

/**
 * One series of a ranked Vigor history (BCR or TTRR). `vigor[i]` and `rank[i]`
 * are its stored Vigor and rank on the history's `dates[i]`; null where it has
 * no snapshot or no score that day.
 */
export interface VigorHistorySeries {
  kind: VigorSeriesKind
  /** Its Basket id or Symbol; unique within a kind. */
  key: string
  name: string
  vigor: (number | null)[]
  rank: (number | null)[]
  /** ISO date its history is computed to; null when it couldn't be. */
  through: string | null
}

/**
 * The day-by-day ranking by Vigor of a scope: BCR (Baskets and Benchmarks) or
 * TTRR (a Portfolio's Holdings). Rank 1 is the highest Vigor that day; equal
 * scores share the best rank (1, 2, 2, 4).
 */
export interface VigorHistory {
  start: string
  end: string
  /** ISO business days, ascending; the last one is today's ranking. */
  dates: string[]
  series: VigorHistorySeries[]
}
