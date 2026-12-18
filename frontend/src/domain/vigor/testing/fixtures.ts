import type { Vigor, VigorHistory, VigorHistorySeries } from '../types'

/** A ranked Vigor history over `dates`; each series' Vigor defaults to 100 − 10·rank. */
export function historyOf(
  dates: string[],
  series: (Pick<VigorHistorySeries, 'key' | 'rank'> & Partial<VigorHistorySeries>)[] = [],
): VigorHistory {
  return {
    start: dates[0] ?? '2026-01-01',
    end: dates[dates.length - 1] ?? '2026-01-01',
    dates,
    series: series.map((s) => ({
      kind: 'basket',
      name: s.key,
      vigor: s.rank.map((r) => (r === null ? null : 100 - 10 * r)),
      through: dates[dates.length - 1] ?? null,
      ...s,
    })),
  }
}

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
