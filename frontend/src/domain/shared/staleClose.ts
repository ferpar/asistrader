/**
 * Whether a Last Close is stale (GLOSSARY: Last Close).
 *
 * Tickbase's Nightly Run (05:00 UTC, Tuesday to Saturday) stores each
 * weekday's close the morning after. There is no exchange calendar here, and
 * holidays can leave two weekdays in a row without a session (Christmas Eve
 * and Christmas Day, Good Friday and Easter Monday), so a close is stale once
 * three weekdays that should be stored by now have none. A longer market
 * holiday, or an instrument that stopped trading, is flagged too: its price
 * really is that old.
 */

/** This many weekdays without a close make the last one stale. */
export const STALE_AFTER_WEEKDAYS = 3

/** The previous day's closes are expected by this hour (UTC): the Nightly Run
 *  starts at 05:00 and normally takes minutes. */
const EXPECTED_BY_UTC_HOUR = 8

const MS_PER_HOUR = 3_600_000
const MS_PER_DAY = 24 * MS_PER_HOUR

/** Days since the epoch of a date-only value (`parseDateOnly`). */
const dayNumber = (d: Date) => Date.UTC(d.getFullYear(), d.getMonth(), d.getDate()) / MS_PER_DAY

/** Monday–Friday days up to and including day number `day`, from a fixed Monday. */
function weekdaysThrough(day: number): number {
  const sinceMonday = day + 3 // day 0, 1 January 1970, was a Thursday
  return Math.floor(sinceMonday / 7) * 5 + Math.min((((sinceMonday % 7) + 7) % 7) + 1, 5)
}

/** Whether a close of the session on `closeDate` (date-only) is stale at `now`.
 *  The same for every viewer, whatever their time zone. */
export function isCloseStale(closeDate: Date, now: Date): boolean {
  const expected = Math.floor((now.getTime() - EXPECTED_BY_UTC_HOUR * MS_PER_HOUR) / MS_PER_DAY) - 1
  return weekdaysThrough(expected) - weekdaysThrough(dayNumber(closeDate)) >= STALE_AFTER_WEEKDAYS
}

/** An instrument and the date of its Last Close. */
export interface InstrumentClose {
  symbol: string
  date: Date
}

export interface StaleCloses {
  /** The instruments whose close is stale, most recent first. */
  stale: InstrumentClose[]
  /** How many instruments were looked at. */
  total: number
}

/** The stale ones among a group of Last Closes; null when none is. */
export function staleCloses(closes: readonly InstrumentClose[], now: Date): StaleCloses | null {
  const stale = closes
    .filter((c) => isCloseStale(c.date, now))
    .sort((a, b) => b.date.getTime() - a.date.getTime() || a.symbol.localeCompare(b.symbol))
  return stale.length === 0 ? null : { stale, total: closes.length }
}

/** Whether at least half are stale: a failing update rather than a few
 *  instruments that stopped trading. */
export function isMostlyStale({ stale, total }: StaleCloses): boolean {
  return stale.length * 2 >= total
}
