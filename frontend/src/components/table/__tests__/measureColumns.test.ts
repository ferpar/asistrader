import { describe, expect, it } from 'vitest'
import { buildTickerIndicators } from '../../../domain/radar/indicatorBuild'
import type { DatedClose } from '../../../domain/radar/types'
import { sortRows } from '../../../hooks/useMultiSort'
import { MEASURE_COLUMNS, isMeasureKey, measureColumn, measureValue, type MeasureKey } from '../measureColumns'

/**
 * 300 trading days of a steady climb: raw close = 100 + i (last 50 closes
 * 350..399, mean 374.5, slope 1/day, perfect fit). Adjusted closes are 100
 * except latest = 120, 63 back = 80, 126 back = 60, 252 back = 50.
 */
const ADJ: Record<number, number> = { 299: 120, 236: 80, 173: 60, 47: 50 }
function climbing(n = 300): DatedClose[] {
  const start = Date.UTC(2024, 0, 1)
  return Array.from({ length: n }, (_, i) => ({
    date: new Date(start + i * 86_400_000).toISOString().slice(0, 10),
    close: 100 + i,
    adjClose: ADJ[i] ?? 100,
  }))
}

const tone = (key: MeasureKey, value: number) => measureColumn(key).tone(value)

describe('MEASURE_COLUMNS', () => {
  it('lists the measures in the shared column order', () => {
    expect(MEASURE_COLUMNS.map((c) => c.label)).toEqual([
      'Momentum',
      'Clean Mom.',
      'r1M',
      'r3M',
      'r6M',
      'r1Y',
      'Bullish',
      'LR50 %/d',
      'LR50 R²',
      'Trend %/yr',
      'RSI',
    ])
  })

  it('has no column called TIR, and explains the Trend Rate in its tooltip', () => {
    expect(MEASURE_COLUMNS.some((c) => /\bTIR\b/.test(c.label))).toBe(false)
    expect(measureColumn('trendRate').title).toMatch(/Trend Rate/)
    expect(measureColumn('trendRate').title).toMatch(/50-day/)
  })

  it('reads each measure from an indicator set', () => {
    const ind = buildTickerIndicators('KO', climbing(), null)
    expect(measureValue(ind, 'momentum')).toBeCloseTo(0.63, 10)
    expect(measureValue(ind, 'cleanMomentum')).toBe(ind.cleanMomentum.score)
    expect(measureValue(ind, 'cleanMomentum')).toBeGreaterThan(0)
    expect(measureValue(ind, 'r1m')).toBeCloseTo(0.2, 10)
    expect(measureValue(ind, 'r3m')).toBeCloseTo(0.5, 10)
    expect(measureValue(ind, 'r6m')).toBeCloseTo(1.0, 10)
    expect(measureValue(ind, 'r1y')).toBeCloseTo(1.4, 10)
    expect(measureValue(ind, 'bullish')).toBe(10)
    expect(measureValue(ind, 'lrSlope')).toBeCloseTo(1 / 374.5, 12)
    expect(measureValue(ind, 'lrR2')).toBeCloseTo(1, 12)
    expect(measureValue(ind, 'trendRate')).toBeCloseTo(365 / 374.5, 10)
    expect(measureValue(ind, 'rsi')).toBe(100)
  })

  it('has every measure empty for an instrument not measured yet', () => {
    for (const c of MEASURE_COLUMNS) expect(measureValue(undefined, c.key)).toBeNull()
  })

  it('formats returns and slopes as percentages, R² to two places and RSI whole', () => {
    expect(measureColumn('momentum').format(0.1234)).toBe('12.34%')
    expect(measureColumn('r1y').format(-0.05)).toBe('-5.00%')
    expect(measureColumn('trendRate').format(0.5)).toBe('50.00%')
    expect(measureColumn('lrR2').format(0.876)).toBe('0.88')
    expect(measureColumn('bullish').format(7)).toBe('7')
    expect(measureColumn('rsi').format(55.6)).toBe('56')
  })

  it('tells measure keys from other columns', () => {
    expect(isMeasureKey('trendRate')).toBe(true)
    expect(isMeasureKey('tir')).toBe(false)
    expect(isMeasureKey('ticker')).toBe(false)
  })
})

describe('measure colour rules', () => {
  it.each<MeasureKey>(['momentum', 'cleanMomentum', 'r1m', 'r3m', 'r6m', 'r1y', 'lrSlope', 'trendRate'])(
    '%s is green above zero, red below, neutral at zero',
    (key) => {
      expect(tone(key, 0.01)).toBe('positive')
      expect(tone(key, -0.01)).toBe('negative')
      expect(tone(key, 0)).toBe('neutral')
    },
  )

  it('RSI is red when overbought, green when oversold, neutral in between', () => {
    expect(tone('rsi', 70)).toBe('negative')
    expect(tone('rsi', 85)).toBe('negative')
    expect(tone('rsi', 30)).toBe('positive')
    expect(tone('rsi', 12)).toBe('positive')
    expect(tone('rsi', 50)).toBe('neutral')
    expect(tone('rsi', 69.9)).toBe('neutral')
  })

  it.each<MeasureKey>(['bullish', 'lrR2'])('%s is always neutral', (key) => {
    for (const v of [0, 0.5, 1, 10, -1]) expect(tone(key, v)).toBe('neutral')
  })

  it('covers every measure with one of the rules above', () => {
    const covered = ['momentum', 'cleanMomentum', 'r1m', 'r3m', 'r6m', 'r1y', 'lrSlope', 'trendRate', 'rsi', 'bullish', 'lrR2']
    expect(MEASURE_COLUMNS.map((c) => c.key).sort()).toEqual([...covered].sort())
  })
})

describe('sorting by a measure', () => {
  const rows = [
    { id: 'missing', ind: undefined },
    { id: 'measured', ind: buildTickerIndicators('UP', climbing(), null) },
    { id: 'short', ind: buildTickerIndicators('SHORT', climbing(10), null) },
  ]
  const value = (row: (typeof rows)[number], key: MeasureKey) => measureValue(row.ind, key)

  it.each(['asc', 'desc'] as const)('puts missing values last when %s', (dir) => {
    for (const c of MEASURE_COLUMNS) {
      const sorted = sortRows(rows, [{ key: c.key, dir }], value)
      expect(sorted[0].id).toBe('measured')
    }
  })
})
