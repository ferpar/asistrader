import { describe, it, expect } from 'vitest'
import { parseDateOnly } from '../../../utils/dateOnly'
import { isCloseStale, mostlyStaleCloses, staleCloses } from '../staleClose'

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

  it('is null when every close is fresh, or there are none', () => {
    expect(staleCloses([close('2026-12-29')], now)).toBeNull()
    expect(staleCloses([], now)).toBeNull()
  })

  it('counts the stale ones and gives the newest of them', () => {
    const dates = [close('2026-12-23'), close('2026-12-29'), close('2026-12-24')]
    expect(staleCloses(dates, now)).toEqual({ stale: 2, total: 3, newest: close('2026-12-24') })
  })
})

describe('mostlyStaleCloses', () => {
  const now = utc('2026-12-30T12:00')
  const old = close('2026-12-24')
  const fresh = close('2026-12-29')

  it('ignores a few stopped instruments, and reports half or more', () => {
    expect(mostlyStaleCloses([old, fresh, fresh], now)).toBeNull()
    expect(mostlyStaleCloses([old, fresh], now)?.stale).toBe(1)
  })
})
