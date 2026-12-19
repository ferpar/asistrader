import { describe, expect, it } from 'vitest'
import type { DatedClose } from '../../radar/types'
import { dayIso, isoDay } from '../targetPace'
import { calendarTargetPace, calendarTargetYear } from '../calendarYear'

/** Daily closes from `from` to `to` (inclusive), starting at `first` and rising `step` a day. */
function daily(from: string, to: string, first: number, step: number): DatedClose[] {
  return Array.from({ length: isoDay(to) - isoDay(from) + 1 }, (_, i) => ({
    date: dayIso(isoDay(from) + i),
    close: first + step * i,
  }))
}

/** Weekday closes only (a stock market), same shape as `daily`. */
const weekdays = (closes: DatedClose[]) =>
  closes.filter((c) => {
    const dow = new Date(`${c.date}T00:00:00Z`).getUTCDay()
    return dow !== 0 && dow !== 6
  })

// 2025-06-01 to 2026-12-18, 0.02 a day from 50: 54.28 on 2026-01-01, 61.3 on 2026-12-18.
const TWO_YEARS = daily('2025-06-01', '2026-12-18', 50, 0.02)
const closeOn = (closes: DatedClose[], date: string) => closes.find((c) => c.date === date)!.close

describe('calendarTargetYear', () => {
  it('runs from the year’s first close to 31 December', () => {
    expect(calendarTargetYear(TWO_YEARS, '2026-12-19')).toEqual({
      start: '2026-01-01',
      startPrice: closeOn(TWO_YEARS, '2026-01-01'),
      basis: 'year’s first close',
      deadline: '2026-12-31',
    })
  })

  it('starts from the first session when the market is shut on 1 January', () => {
    // 2026-01-01 is a Thursday; take it out as a holiday, with the weekend after.
    const closes = weekdays(TWO_YEARS).filter((c) => c.date !== '2026-01-01')
    const year = calendarTargetYear(closes, '2026-12-19')!

    expect(year.start).toBe('2026-01-02')
    expect(year.startPrice).toBe(closeOn(TWO_YEARS, '2026-01-02'))
  })

  it('in early January, starts from the one close of the year so far', () => {
    const closes = daily('2025-06-01', '2026-01-02', 50, 0.1).filter((c) => c.date !== '2026-01-01')
    const year = calendarTargetYear(closes, '2026-01-03')!

    expect(year.start).toBe('2026-01-02')
    expect(year.deadline).toBe('2026-12-31')
  })

  it('has no year before the year’s first close', () => {
    const lastYear = daily('2025-06-01', '2025-12-31', 50, 0.1)
    expect(calendarTargetYear(lastYear, '2026-01-01')).toBeNull()
    expect(calendarTargetYear(lastYear, '2026-01-04')).toBeNull()
  })

  it('takes the as-of day’s year, not last year’s, nor a close after the as-of day', () => {
    // As of 2025-12-31 the year is 2025's, though the closes run into 2026.
    expect(calendarTargetYear(TWO_YEARS, '2025-12-31')!.start).toBe('2025-06-01')
    expect(calendarTargetYear(TWO_YEARS, '2025-12-31')!.deadline).toBe('2025-12-31')
  })

  it('starts a series that begins mid-year from its own first close', () => {
    const listed = daily('2026-07-15', '2026-12-18', 20, 0.05)
    expect(calendarTargetYear(listed, '2026-12-19')).toEqual({
      start: '2026-07-15',
      startPrice: 20,
      basis: 'year’s first close',
      deadline: '2026-12-31',
    })
  })
})

describe('calendarTargetPace', () => {
  it('measures against the year’s first close, with speeds reaching back into last year', () => {
    const pace = calendarTargetPace(TWO_YEARS, 0.3, '2026-12-19').pace!
    const start = closeOn(TWO_YEARS, '2026-01-01')

    expect(pace.targetPrice).toBeCloseTo(start * 1.3)
    expect(pace.daysLeft).toBe(12)
    // 70.564 is 9.264 away from 61.3: 463.2 days at 0.02 a day, with 12 left.
    expect(pace.eta50).toBeCloseTo(463.2)
    expect(pace.eta200).toBeCloseTo(463.2)
    expect(pace.state).toBe('behind')
    expect([pace.lo, pace.hi]).toEqual([-451, -451])
  })

  it('follows the Yearly Target', () => {
    // 1.1 × 54.28 = 59.71, under the last close.
    expect(calendarTargetPace(TWO_YEARS, 0.1, '2026-12-19').pace!.state).toBe('reached')
  })

  it('in early January, runs on last year’s sessions for its speeds', () => {
    // One close this year (1 January, 71.4): price = baseline, rising 0.1 a day.
    const closes = daily('2025-06-01', '2026-01-01', 50, 0.1)
    const { pace } = calendarTargetPace(closes, 0.3, '2026-01-01')

    expect(pace!.year.start).toBe('2026-01-01')
    expect(pace!.price).toBe(pace!.year.startPrice)
    expect(pace!.daysLeft).toBe(364)
    // 21.42 to go at 0.1 a day: 214 days, 150 ahead.
    expect(pace!.eta50).toBeCloseTo(214.2)
    expect(pace!.state).toBe('ahead')
    expect([pace!.lo, pace!.hi]).toEqual([150, 150])
  })

  it('says why there is none before the year’s first close', () => {
    const result = calendarTargetPace(daily('2025-06-01', '2025-12-31', 50, 0.1), 0.3, '2026-01-01')
    expect(result.pace).toBeNull()
    expect(result.reason).toMatch(/No close yet this year/)
  })

  it('needs 50 sessions for a series that begins mid-year, then runs from its first close', () => {
    const young = calendarTargetPace(daily('2026-11-20', '2026-12-18', 20, 0.05), 0.3, '2026-12-19')
    expect(young.pace).toBeNull()
    expect(young.reason).toMatch(/Not enough price history/)

    const listed = calendarTargetPace(daily('2026-07-15', '2026-12-18', 20, 0.05), 0.3, '2026-12-19').pace!
    expect(listed.year.startPrice).toBe(20)
    expect(listed.targetPrice).toBeCloseTo(26)
    expect(listed.state).toBe('reached')
  })

  it('says why there is none without closes', () => {
    expect(calendarTargetPace([], 0.3, '2026-12-19')).toEqual({ pace: null, reason: 'No price history' })
  })
})
