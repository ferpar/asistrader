import { describe, expect, it } from 'vitest'
import { convictionTone, describeConvictionHistory, fmtConviction } from '../format'
import type { ConvictionEntry } from '../types'

const at = (iso: string) => new Date(`${iso}T12:00:00`)
const NOW = at('2026-12-18')

describe('fmtConviction', () => {
  it('signs every value and reads none as a dash', () => {
    expect([-2, -1, 0, 1, 2, null].map((v) => fmtConviction(v as never))).toEqual([
      '−2',
      '−1',
      '0',
      '+1',
      '+2',
      '—',
    ])
  })
})

describe('convictionTone', () => {
  it('runs red to green', () => {
    expect([-2, -1, 0, 1, 2, null].map((v) => convictionTone(v as never))).toEqual([
      'strongNegative',
      'negative',
      'neutral',
      'positive',
      'strongPositive',
      'none',
    ])
  })
})

describe('describeConvictionHistory', () => {
  it('lists the history newest first, the latest as "since"', () => {
    const history: ConvictionEntry[] = [
      { value: 1, setAt: at('2026-12-03') },
      { value: -1, setAt: at('2026-11-12') },
    ]
    expect(describeConvictionHistory(history, NOW)).toBe('+1 since 3 Dec · was −1 from 12 Nov')
  })

  it('shows a cleared entry as none', () => {
    const history: ConvictionEntry[] = [
      { value: null, setAt: at('2026-12-10') },
      { value: 2, setAt: at('2026-12-01') },
    ]
    expect(describeConvictionHistory(history, NOW)).toBe('none since 10 Dec · was +2 from 1 Dec')
  })

  it('adds the year to dates from another year', () => {
    const history: ConvictionEntry[] = [{ value: 0, setAt: at('2025-06-30') }]
    expect(describeConvictionHistory(history, NOW)).toBe('0 since 30 Jun 2025')
  })

  it('says when there is no history', () => {
    expect(describeConvictionHistory([], NOW)).toBe('No Conviction set')
  })
})
