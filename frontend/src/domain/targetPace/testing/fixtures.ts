import type { DatedClose } from '../../radar/types'
import { dayIso, isoDay } from '../targetPace'

/**
 * Daily closes for the calendar-year clock, as of 2026-12-19 (12 days left):
 * flat at 100 from `from` to 2026-05-31, then moving `step` a day to
 * 2026-12-18 (201 closes on), so both speeds are `step` and the last close is
 * 100 + 201 × `step`. Every series starts its year at 100 (a series from
 * 2026-05-31 starts mid-year); against a 30% Yearly Target (130), a step of
 * 0.145 is ahead 6d, 0.1 behind 87d, 0.15 reached, and any fall receding.
 */
export function calendarCloses(step: number, from = '2025-11-01'): DatedClose[] {
  const flatUntil = isoDay('2026-05-31')
  return Array.from({ length: isoDay('2026-12-18') - isoDay(from) + 1 }, (_, i) => {
    const day = isoDay(from) + i
    return { date: dayIso(day), close: 100 + Math.max(0, day - flatUntil) * step }
  })
}

/** The day `calendarCloses` measures on: local noon, so every timezone agrees. */
export const CALENDAR_AS_OF = new Date('2026-12-19T12:00:00')
