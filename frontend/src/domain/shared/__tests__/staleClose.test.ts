import { describe, it, expect } from 'vitest'
import { parseDateOnly } from '../../../utils/dateOnly'
import { isCloseStale, isMostlyStale, staleCloses } from '../staleClose'

// December 2026: Wed 23, Thu 24, Fri 25, Mon 28, Tue 29, Wed 30.
const close = (date: string) => parseDateOnly(date)
const utc = (iso: string) => new Date(`${iso}:00Z`)

describe('isCloseStale', () => {
  it('flags the closes of an update stuck since Christmas', () => {
    expect(isCloseStale(close('2026-12-24'), utc('2026-12-30T12:00'))).toBe(true)
    expect(isCloseStale(close('2026-12-23'), utc('2026-12-30T12:00'))).toBe(true)
    expect(isCloseStale(close('2026-12-29'), utc('2026-12-30T12:00'))).toBe(false)
  })

  it('allows two weekdays without a session', () => {
    // Frankfurt closed on the 24th and 25th: nothing new until Tuesday morning.
    expect(isCloseStale(close('2026-12-23'), utc('2026-12-28T20:00'))).toBe(false)
    // Good Friday and Easter Monday 2026 (3 and 6 April).
    expect(isCloseStale(close('2026-04-02'), utc('2026-04-07T20:00'))).toBe(false)
  })

  it('counts a day only once its close should be stored, the next morning (UTC)', () => {
    expect(isCloseStale(close('2026-12-24'), utc('2026-12-30T07:59'))).toBe(false)
    expect(isCloseStale(close('2026-12-24'), utc('2026-12-30T08:00'))).toBe(true)
  })

  it('doesn’t count weekends', () => {
    // Friday 11 December's close, on Wednesday morning: Monday and Tuesday missing.
    expect(isCloseStale(close('2026-12-11'), utc('2026-12-16T12:00'))).toBe(false)
    expect(isCloseStale(close('2026-12-11'), utc('2026-12-17T12:00'))).toBe(true)
    // A weekend's own bar (crypto) counts as the Friday before.
    expect(isCloseStale(close('2026-12-13'), utc('2026-12-16T12:00'))).toBe(false)
  })
})

describe('staleCloses', () => {
  const now = utc('2026-12-30T12:00')
  const of = (symbol: string, date: string) => ({ symbol, date: close(date) })

  it('is null when every close is fresh, or there are none', () => {
    expect(staleCloses([of('AAA', '2026-12-29')], now)).toBeNull()
    expect(staleCloses([], now)).toBeNull()
  })

  it('identifies the stale ones, most recent first', () => {
    const closes = [of('OLD', '2026-12-23'), of('FRESH', '2026-12-29'), of('NEWER', '2026-12-24')]
    expect(staleCloses(closes, now)).toEqual({
      stale: [of('NEWER', '2026-12-24'), of('OLD', '2026-12-23')],
      total: 3,
    })
  })

  it('is mostly stale from half of them', () => {
    const [a, b, c] = [of('A', '2026-12-24'), of('B', '2026-12-29'), of('C', '2026-12-29')]
    expect(isMostlyStale(staleCloses([a, b, c], now)!)).toBe(false)
    expect(isMostlyStale(staleCloses([a, b], now)!)).toBe(true)
  })
})
