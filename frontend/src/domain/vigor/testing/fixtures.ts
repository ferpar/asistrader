import type { Vigor } from '../types'

/**
 * A Vigor of `score` whose breakdown adds up to it: every metric present and
 * scoring `score / 100` on its scale.
 */
export function vigorOf(score: number, asOf = '2026-11-24'): Vigor {
  const weights = { trendRate: 0.3, bullish: 0.25, divergence: 0.2, rsiBand: 0.15, change: 0.1 } as const
  return {
    score,
    asOf,
    metrics: (Object.keys(weights) as (keyof typeof weights)[]).map((key) => ({
      key,
      value: 0,
      normalized: score / 100,
      weight: weights[key],
      contribution: score * weights[key],
    })),
  }
}
