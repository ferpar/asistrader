import { describe, it, expect } from 'vitest'
import { formatLastCloseLabel, lastClose } from '../lastClose'

describe('lastClose', () => {
  it('is the close of the newest stored bar, with its date', () => {
    expect(
      lastClose([
        { date: '2026-12-21', close: 100, adjClose: 99 },
        { date: '2026-12-22', close: 101, adjClose: 100 },
      ]),
    ).toEqual({ close: 101, date: '2026-12-22' })
  })

  it('is null without bars', () => {
    expect(lastClose([])).toBeNull()
  })
})

describe('formatLastCloseLabel', () => {
  const now = new Date(2026, 11, 23, 9, 0)

  it('labels the close with its day and month', () => {
    expect(formatLastCloseLabel('2026-12-22', now)).toBe('close 22 Dec')
  })

  it('adds the year when it is not this year', () => {
    expect(formatLastCloseLabel('2025-12-30', now)).toBe('close 30 Dec 2025')
  })
})
