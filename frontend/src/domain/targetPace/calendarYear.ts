import type { DatedClose } from '../radar/types'
import { targetPaceOrReason, type TargetPaceOrReason, type TargetYear } from './targetPace'

/**
 * The calendar-year clock of a Yearly Target (GLOSSARY.md), for everything
 * outside the Portfolio: a Basket member, a Basket on its Basket Index, a
 * Benchmark. The year starts from its first close and is due on 31
 * December, so they all share one clock and compare directly.
 *
 * A series that starts mid-year (an instrument listed, or an index begun,
 * that year) starts from its own first close, still due on 31 December.
 * Before the year's first close (early January) there is no year yet.
 */

/**
 * The calendar year of `asOf` (ISO date): from the first close dated in that
 * year, on or before `asOf`, due on 31 December. Null while the year has no
 * close yet.
 */
export function calendarTargetYear(closes: readonly DatedClose[], asOf: string): TargetYear | null {
  const year = asOf.slice(0, 4)
  const first = closes.find((c) => {
    const day = c.date.slice(0, 10)
    return day.startsWith(year) && day <= asOf
  })
  if (!first) return null
  return {
    start: first.date.slice(0, 10),
    startPrice: first.close,
    basis: 'year’s first close',
    deadline: `${year}-12-31`,
  }
}

/**
 * Target Pace on `asOf` (ISO date) on the calendar-year clock, from a close
 * series (oldest first) against `yearlyTarget`, or why there is none. The
 * speeds read the whole series, so they reach back into last year.
 */
export function calendarTargetPace(
  closes: readonly DatedClose[],
  yearlyTarget: number,
  asOf: string,
): TargetPaceOrReason {
  if (closes.length === 0) return { pace: null, reason: 'No price history' }
  const year = calendarTargetYear(closes, asOf)
  if (!year) {
    return { pace: null, reason: 'No close yet this year: the Yearly Target starts from the year’s first close' }
  }
  return targetPaceOrReason(closes, year, yearlyTarget, asOf)
}
