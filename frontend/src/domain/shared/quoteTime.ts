/**
 * When a Quote was taken, and whether it's stale (GLOSSARY: Quote, ADR 0010).
 *
 * Tickbase refreshes every tracked Symbol's Quote hourly on weekdays, so a
 * Quote is up to about an hour old on a weekday; one more than two hours old
 * means the refresh is failing. On weekends Quotes stay as of Friday's last
 * refresh, and nothing is flagged.
 *
 * Times are shown in the viewer's local time, and the weekday is the viewer's
 * local date of *now* ("is it a weekday for me"), not Tickbase's UTC one. So
 * where the local week and the UTC week don't line up, Friday's last Quote
 * (23:50 UTC) reads as stale for a while: from local Monday 00:00 until the
 * first Monday refresh (00:50 UTC) for a viewer ahead of UTC, and from two
 * hours after it until local midnight on Friday for one behind UTC.
 */

/** A Quote older than this on a weekday is stale. */
export const QUOTE_STALE_AFTER_MS = 2 * 60 * 60 * 1000

/** Whether a Quote taken at `asOf` is stale at `now`: more than two hours
 *  old on a weekday (by `now`'s local date); never on a weekend. */
export function isQuoteStale(asOf: Date, now: Date): boolean {
  const day = now.getDay()
  if (day === 0 || day === 6) return false
  return now.getTime() - asOf.getTime() > QUOTE_STALE_AFTER_MS
}

/** The wire's `as_of` (ISO 8601, UTC) as a Date; null when absent or unreadable. */
export function parseQuoteTime(value: string | null | undefined): Date | null {
  if (!value) return null
  const parsed = new Date(value)
  return Number.isNaN(parsed.getTime()) ? null : parsed
}

/** The earliest known time: figures built on several Quotes are at least
 *  that fresh. Null when none is known. */
export function oldestQuoteTime(times: Iterable<Date | null | undefined>): Date | null {
  let oldest: Date | null = null
  for (const t of times) {
    if (t && (oldest === null || t.getTime() < oldest.getTime())) oldest = t
  }
  return oldest
}

const pad = (n: number) => String(n).padStart(2, '0')
const hhmm = (d: Date) => `${pad(d.getHours())}:${pad(d.getMinutes())}`
const weekday = (d: Date) => d.toLocaleDateString('en-US', { weekday: 'short' })
const dayMonth = (d: Date) => `${d.getDate()} ${d.toLocaleDateString('en-US', { month: 'short' })}`

function sameLocalDay(a: Date, b: Date): boolean {
  return a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate()
}

const MS_PER_DAY = 86_400_000

/**
 * A Quote's time, short, in local time: "15:00" today, "Fri 23:50" within the
 * last week, "12 Dec 23:50" before that.
 */
export function formatQuoteTime(asOf: Date, now: Date): string {
  if (sameLocalDay(asOf, now)) return hhmm(asOf)
  if (now.getTime() - asOf.getTime() < 6 * MS_PER_DAY) return `${weekday(asOf)} ${hhmm(asOf)}`
  return `${dayMonth(asOf)} ${hhmm(asOf)}`
}

/** The tooltip for a Quote's time: when it was taken, in full, and why it's
 *  flagged when it's stale. */
export function describeQuoteTime(asOf: Date, now: Date): string {
  const taken = `${weekday(asOf)} ${dayMonth(asOf)} ${asOf.getFullYear()}, ${hhmm(asOf)}`
  return isQuoteStale(asOf, now)
    ? `Stale Quote: taken ${taken}, more than 2 hours ago on a weekday (its hourly refresh may be failing)`
    : `Quote taken ${taken}`
}
