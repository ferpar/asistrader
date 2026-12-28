import { annualizedTir, RSI_OVERBOUGHT, RSI_OVERSOLD } from '../../domain/radar/indicators'
import type { TickerIndicators } from '../../domain/radar/types'
import { fmtPct } from '../portfolio/format'

/**
 * The measure columns shared by the Holdings table, the Basket ranking and the
 * Basket members table: one definition per measure (header, value, format,
 * colour rule, sort key), read from an indicator set. Each table keeps its own
 * row type and its own leading/trailing columns; adding a measure here adds it
 * to all three.
 */

export type MeasureKey =
  | 'momentum'
  | 'cleanMomentum'
  | 'r1m'
  | 'r3m'
  | 'r6m'
  | 'r1y'
  | 'bullish'
  | 'lrSlope'
  | 'lrR2'
  | 'trendRate'
  | 'rsi'

/** How a measure's value is coloured: green, red or not at all. */
export type MeasureTone = 'positive' | 'negative' | 'neutral'

export interface MeasureColumn {
  /** Also the column's sort key. */
  key: MeasureKey
  label: string
  /** Header tooltip: what the measure is. */
  title: string
  /** Null when the history is too short to compute it. */
  value: (indicators: TickerIndicators) => number | null
  format: (value: number) => string
  tone: (value: number) => MeasureTone
  /** The value is a fraction shown as a percentage (0.05 → 5.00%), so a
   *  threshold is typed in percent. */
  percent?: boolean
  /** Shown bold (the headline measure). */
  strong?: boolean
}

/** Green above zero, red below. */
export const bySign = (value: number): MeasureTone =>
  value > 0 ? 'positive' : value < 0 ? 'negative' : 'neutral'

/** RSI zone: red when overbought, green when oversold, neutral in between. */
export const byRsiZone = (value: number): MeasureTone =>
  value >= RSI_OVERBOUGHT ? 'negative' : value <= RSI_OVERSOLD ? 'positive' : 'neutral'

const neutral = (): MeasureTone => 'neutral'

const ret = (key: 'r1m' | 'r3m' | 'r6m' | 'r1y', label: string, days: number): MeasureColumn => ({
  key,
  label,
  title: `Return over ${days} trading days (adjusted closes)`,
  value: (ind) => ind.momentum[key],
  format: fmtPct,
  percent: true,
  tone: bySign,
})

export const MEASURE_COLUMNS: readonly MeasureColumn[] = [
  {
    key: 'momentum',
    label: 'Momentum',
    title: 'Momentum Score: 0.35·r1M + 0.30·r3M + 0.20·r6M + 0.15·r1Y (adjusted closes)',
    value: (ind) => ind.momentum.score,
    format: fmtPct,
    percent: true,
    tone: bySign,
    strong: true,
  },
  {
    key: 'cleanMomentum',
    label: 'Clean Mom.',
    title:
      "Clean Momentum: the Momentum Score's weights on each window's fitted trend × its R² (adjusted closes), so steady climbs score above sudden jumps. A ranking score, not a return",
    value: (ind) => ind.cleanMomentum.score,
    format: fmtPct,
    percent: true,
    tone: bySign,
  },
  ret('r1m', 'r1M', 21),
  ret('r3m', 'r3M', 63),
  ret('r6m', 'r6M', 126),
  ret('r1y', 'r1Y', 252),
  {
    key: 'bullish',
    label: 'Bullish',
    title: 'SMA structure: bullish-ordered pairs out of 10',
    value: (ind) => ind.sma.bullishScore,
    format: (v) => String(v),
    tone: neutral,
  },
  {
    key: 'lrSlope',
    label: 'LR50 %/d',
    title: '50-day linear regression slope, % per day',
    value: (ind) => ind.linearRegression.lr50.slopePct,
    format: fmtPct,
    percent: true,
    tone: bySign,
  },
  {
    key: 'lrR2',
    label: 'LR50 R²',
    title: 'Fit of the 50-day linear regression',
    value: (ind) => ind.linearRegression.lr50.r2,
    format: (v) => v.toFixed(2),
    tone: neutral,
  },
  {
    key: 'trendRate',
    label: 'Trend %/yr',
    title:
      'Trend Rate: the 50-day linear regression slope (% per day) × 365. A measure of price trend, not a return (neither Simple TIR nor XIRR)',
    value: (ind) => annualizedTir(ind.linearRegression.lr50.slopePct),
    format: fmtPct,
    percent: true,
    tone: bySign,
  },
  {
    key: 'rsi',
    label: 'RSI',
    title: '14-day RSI: red when overbought (≥ 70), green when oversold (≤ 30)',
    value: (ind) => ind.rsi.latest,
    format: (v) => v.toFixed(0),
    tone: byRsiZone,
  },
]

const BY_KEY = new Map(MEASURE_COLUMNS.map((c) => [c.key as string, c]))

/** Each measure's header label by sort key (for a table's sort bar). */
export const MEASURE_LABELS = Object.fromEntries(MEASURE_COLUMNS.map((c) => [c.key, c.label])) as Record<
  MeasureKey,
  string
>

export function isMeasureKey(key: string): key is MeasureKey {
  return BY_KEY.has(key)
}

export function measureColumn(key: MeasureKey): MeasureColumn {
  return BY_KEY.get(key)!
}

/** A measure's value, null while the instrument hasn't been measured (or can't be). */
export function measureValue(indicators: TickerIndicators | undefined, key: MeasureKey): number | null {
  return indicators ? measureColumn(key).value(indicators) : null
}
