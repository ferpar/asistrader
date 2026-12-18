import type { Vigor, VigorMetricKey } from '../../domain/vigor/types'
import { fmtPct } from '../portfolio/format'
import type { FilterField } from './rowFilters'

/**
 * The Vigor column, shared by any table whose rows carry a Vigor (Holdings and
 * Basket members today; the Basket ranking's Baskets and Benchmarks once they
 * have one): its sort key, header, filter field and the breakdown's labels.
 * A table supplies each row's `Vigor`; where it comes from is the table's
 * business.
 */

export const VIGOR_KEY = 'vigor'
export const VIGOR_LABEL = 'Vigor'
export const VIGOR_TITLE =
  'Vigor: absolute 0–100 technical score from trend rates (30%), SMA structure (25%), RSI divergence (20%), RSI band (15%) and short-term change (10%), each on a fixed scale, so it means the same in every table. Hover a value for its breakdown'

/** A row's Vigor score, null while it hasn't been scored (or can't be). */
export function vigorScore(vigor: Vigor | undefined): number | null {
  return vigor?.score ?? null
}

/** The Vigor column as a filter field, reading each row's Vigor. */
export function vigorField<R>(vigorOf: (row: R) => Vigor | undefined): FilterField<R> {
  return {
    key: VIGOR_KEY,
    label: VIGOR_LABEL,
    value: (row) => vigorScore(vigorOf(row)),
    format: (v) => v.toFixed(0),
  }
}

/** Hue of a Vigor on a red (0) → amber → green (100) scale; clamped. */
export function vigorHue(score: number): number {
  return Math.round(Math.min(100, Math.max(0, score)) * 1.2)
}

const signed = (text: string, value: number) => (value > 0 ? `+${text}` : text)
const STRENGTHS = ['', 'weak', 'moderate', 'strong']

/** Each metric's label and how its raw value reads in the breakdown. */
export const VIGOR_METRICS: Record<VigorMetricKey, { label: string; title: string; format: (value: number) => string }> = {
  trendRate: {
    label: 'Trend rates',
    title: 'Mean of the LR20, LR50 and LR200 slopes, annualised',
    format: (v) => `${signed(fmtPct(v), v)}/yr`,
  },
  bullish: {
    label: 'SMA structure',
    title: 'Bullish-ordered pairs of price, SMA5, SMA20, SMA50, SMA200',
    format: (v) => `${v.toFixed(0)}/10`,
  },
  divergence: {
    label: 'RSI divergence',
    title: 'Bullish divergence strength minus bearish (weak 1, moderate 2, strong 3)',
    format: (v) =>
      v === 0 ? 'none' : `${signed(v.toFixed(0), v)} ${v > 0 ? 'bullish' : 'bearish'} ${STRENGTHS[Math.abs(v)] ?? ''}`.trim(),
  },
  rsiBand: {
    label: 'RSI band',
    title: 'Points below 30 (oversold, favoured) or minus points above 70 (overbought); 0 inside the band',
    format: (v) => (v === 0 ? 'in band' : `${v > 0 ? 'oversold' : 'overbought'} ${Math.abs(v).toFixed(1)}`),
  },
  change: {
    label: 'Short-term change',
    title: 'Mean of the 5-day and 50-day average daily change',
    format: (v) => `${signed(fmtPct(v), v)}/d`,
  },
}
