import { describe, it, expect } from 'vitest'
import {
  describeQuoteTime,
  formatQuoteTime,
  isQuoteStale,
  oldestQuoteTime,
  parseQuoteTime,
  utcWeekdayMsBetween,
} from '../quoteTime'

// December 2026: Thu 17, Fri 18, Sat 19, Sun 20, Mon 21, Tue 22, Wed 23.
// Display is local: `at` builds a local time, so the format tests hold in
// any time zone. Staleness is UTC: `utc` builds an instant, and the stale
// tests must give the same answers in every time zone (the suite is run
// under TZ=America/Los_Angeles and TZ=Asia/Tokyo too).
const at = (day: number, hour: number, minute = 0) => new Date(2026, 11, day, hour, minute)
const utc = (day: number, hour: number, minute = 0, second = 0) =>
  new Date(Date.UTC(2026, 11, day, hour, minute, second))
const MINUTE = 60 * 1000
const HOUR = 60 * MINUTE

describe('utcWeekdayMsBetween', () => {
  it('counts only the time on UTC weekdays', () => {
    // Fri 23:50 → Mon 01:00 UTC: 10 min of Friday + 60 min of Monday.
    expect(utcWeekdayMsBetween(utc(18, 23, 50), utc(21, 1, 0))).toBe(70 * MINUTE)
    // Within one weekday, it's plain elapsed time; across a weekday midnight too.
    expect(utcWeekdayMsBetween(utc(23, 10, 0), utc(23, 12, 1))).toBe(2 * HOUR + MINUTE)
    expect(utcWeekdayMsBetween(utc(17, 23, 0), utc(18, 0, 30))).toBe(90 * MINUTE)
    // All weekend: nothing.
    expect(utcWeekdayMsBetween(utc(19, 0, 0), utc(21, 0, 0))).toBe(0)
  })

  it('stops counting past the cap', () => {
    const counted = utcWeekdayMsBetween(utc(1, 0, 0), utc(23, 12, 0), 2 * HOUR)
    expect(counted).toBeGreaterThan(2 * HOUR)
    expect(counted).toBeLessThanOrEqual(24 * HOUR)
  })
})

describe('isQuoteStale', () => {
  it('is fresh up to two hours old on a weekday, stale past that', () => {
    expect(isQuoteStale(utc(23, 10, 0), utc(23, 12, 0))).toBe(false) // exactly 2 h
    expect(isQuoteStale(utc(23, 10, 0), utc(23, 12, 0, 1))).toBe(true)
    expect(isQuoteStale(utc(23, 10, 0), utc(23, 12, 1))).toBe(true)
    expect(isQuoteStale(utc(23, 14, 50), utc(23, 15, 0))).toBe(false)
  })

  it('never flags a Quote while it is the weekend in UTC, however old', () => {
    const fridayLast = utc(18, 23, 50)
    expect(isQuoteStale(fridayLast, utc(19, 0, 0))).toBe(false) // Saturday
    expect(isQuoteStale(fridayLast, utc(20, 23, 59))).toBe(false) // Sunday night
    expect(isQuoteStale(utc(11, 12, 0), utc(20, 12, 0))).toBe(false) // a week old, Sunday
  })

  it('doesn’t count the weekend: Friday’s last Quote stays fresh until Monday’s first refresh is due', () => {
    const fridayLast = utc(18, 23, 50)
    expect(isQuoteStale(fridayLast, utc(21, 0, 1))).toBe(false) // 11 min of weekday time
    expect(isQuoteStale(fridayLast, utc(21, 1, 0))).toBe(false) // 70 min
    expect(isQuoteStale(fridayLast, utc(21, 1, 50))).toBe(false) // exactly 2 h
    expect(isQuoteStale(fridayLast, utc(21, 2, 30))).toBe(true) // 160 min: Monday's refresh isn't landing
  })

  it('on Monday morning, a Quote from Monday’s refreshes is fresh', () => {
    expect(isQuoteStale(utc(21, 8, 50), utc(21, 9, 0))).toBe(false)
  })

  it('flags a Quote whose refresh stopped on Friday once the week starts', () => {
    // Taken Fri 15:00: already 9 h of Friday by Saturday, but nothing is
    // flagged until Monday comes (in UTC).
    expect(isQuoteStale(utc(18, 15, 0), utc(19, 10, 0))).toBe(false)
    expect(isQuoteStale(utc(18, 15, 0), utc(21, 0, 0))).toBe(true)
  })

  it('is the same instant-for-instant whatever the viewer’s time zone', () => {
    // A viewer behind UTC on Friday evening (it's already Saturday in UTC)
    // and one ahead of UTC on Monday just after midnight (still Sunday in
    // UTC) both see Friday's last Quote as fresh.
    expect(isQuoteStale(utc(18, 23, 50), utc(19, 4, 0))).toBe(false)
    expect(isQuoteStale(utc(18, 23, 50), utc(20, 15, 30))).toBe(false)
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
    expect(text).toMatch(/over 2 hours of weekday time old/)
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
