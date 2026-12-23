import { describe, it, expect } from 'vitest'
import {
  describeQuoteTime,
  formatQuoteTime,
  isQuoteStale,
  oldestQuoteTime,
  parseQuoteTime,
} from '../quoteTime'

// Local times (the viewer's), so the tests hold in any time zone.
// December 2026: Fri 18, Sat 19, Sun 20, Mon 21, Tue 22, Wed 23.
const at = (day: number, hour: number, minute = 0) => new Date(2026, 11, day, hour, minute)
const HOUR = 60 * 60 * 1000

describe('isQuoteStale', () => {
  it('is fresh up to two hours old on a weekday', () => {
    const now = at(23, 15, 0)
    expect(isQuoteStale(at(23, 14, 50), now)).toBe(false)
    expect(isQuoteStale(new Date(now.getTime() - 2 * HOUR), now)).toBe(false)
  })

  it('is stale once more than two hours old on a weekday', () => {
    const now = at(23, 15, 0)
    expect(isQuoteStale(new Date(now.getTime() - 2 * HOUR - 1), now)).toBe(true)
    expect(isQuoteStale(at(22, 23, 50), now)).toBe(true)
  })

  it('never flags a Quote on a weekend, however old', () => {
    const fridayLast = at(18, 23, 50)
    expect(isQuoteStale(fridayLast, at(19, 10, 0))).toBe(false) // Saturday
    expect(isQuoteStale(fridayLast, at(20, 23, 59))).toBe(false) // Sunday night
    expect(isQuoteStale(at(11, 12, 0), at(20, 12, 0))).toBe(false) // a week old, Sunday
  })

  it('on Monday morning, flags Friday’s Quote but not a Monday one', () => {
    const mondayMorning = at(21, 9, 0)
    // Monday's hourly refreshes have run: a Quote from this morning is fresh.
    expect(isQuoteStale(at(21, 8, 50), mondayMorning)).toBe(false)
    // Still Friday's: Monday's refresh isn't landing.
    expect(isQuoteStale(at(18, 23, 50), mondayMorning)).toBe(true)
  })

  it('goes by the local date of now: just past local Monday midnight, Friday’s Quote is stale', () => {
    expect(isQuoteStale(at(18, 23, 50), at(20, 23, 59))).toBe(false) // still Sunday
    expect(isQuoteStale(at(18, 23, 50), at(21, 0, 1))).toBe(true) // Monday
  })
})

describe('formatQuoteTime', () => {
  it('shows only the time for a Quote taken today', () => {
    expect(formatQuoteTime(at(23, 15, 0), at(23, 15, 20))).toBe('15:00')
    expect(formatQuoteTime(at(23, 9, 5), at(23, 15, 20))).toBe('09:05')
  })

  it('adds the weekday for one taken earlier this week', () => {
    expect(formatQuoteTime(at(18, 23, 50), at(21, 9, 0))).toBe('Fri 23:50')
    expect(formatQuoteTime(at(22, 23, 50), at(23, 0, 10))).toBe('Tue 23:50')
  })

  it('adds the date for one more than about a week old', () => {
    expect(formatQuoteTime(at(11, 23, 50), at(21, 9, 0))).toBe('11 Dec 23:50')
  })
})

describe('describeQuoteTime', () => {
  it('says when a fresh Quote was taken', () => {
    expect(describeQuoteTime(at(23, 14, 50), at(23, 15, 0))).toBe('Quote taken Wed 23 Dec 2026, 14:50')
  })

  it('says a stale Quote is stale, and when it was taken', () => {
    const text = describeQuoteTime(at(18, 23, 50), at(21, 9, 0))
    expect(text).toMatch(/^Stale Quote: taken Fri 18 Dec 2026, 23:50/)
    expect(text).toMatch(/more than 2 hours ago/)
  })
})

describe('parseQuoteTime', () => {
  it('reads the wire’s UTC time', () => {
    expect(parseQuoteTime('2026-12-14T09:50:03Z')?.toISOString()).toBe('2026-12-14T09:50:03.000Z')
  })

  it('is null when absent or unreadable', () => {
    expect(parseQuoteTime(undefined)).toBeNull()
    expect(parseQuoteTime(null)).toBeNull()
    expect(parseQuoteTime('yesterday')).toBeNull()
  })
})

describe('oldestQuoteTime', () => {
  it('is the earliest known time', () => {
    expect(oldestQuoteTime([at(23, 14, 50), null, at(23, 13, 50), undefined])).toEqual(at(23, 13, 50))
  })

  it('is null when no time is known', () => {
    expect(oldestQuoteTime([])).toBeNull()
    expect(oldestQuoteTime([null, undefined])).toBeNull()
  })
})
