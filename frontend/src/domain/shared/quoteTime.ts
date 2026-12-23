/**
 * When a Quote was taken, and whether it's stale (GLOSSARY: Quote, ADR 0010).
 *
 * Staleness follows Tickbase's schedule, which is in UTC: it refreshes every
 * tracked Symbol's Quote hourly at :50 on UTC weekdays, so Friday 23:50 UTC
 * is the last refresh until Monday 00:50 UTC. A Quote is stale once more than
 * two hours of UTC-weekday time (Mon–Fri UTC; Sat 00:00 → Mon 00:00 UTC
 * doesn't count) have passed since it was taken, which only happens when the
 * refresh is failing; and nothing is flagged while it's the weekend in UTC.
 * So staleness is the same for every viewer, whatever their time zone; only
 * the display (`formatQuoteTime`, `describeQuoteTime`) is in local time.
 */

/** More than this much UTC-weekday time since a Quote was taken makes it stale. */
export const QUOTE_STALE_AFTER_MS = 2 * 60 * 60 * 1000

const isUtcWeekend = (d: Date) => d.getUTCDay() === 0 || d.getUTCDay() === 6

/**
 * Milliseconds between `from` and `to` that fall on a UTC weekday (Mon–Fri),
 * counting at most `cap` (the stale rule only needs to know it passed 2 h, so
 * a Quote weeks old doesn't walk every day since).
 */
export function utcWeekdayMsBetween(from: Date, to: Date, cap = Infinity): number {
  const end = to.getTime()
  let t = from.getTime()
  let total = 0
  while (t < end && total <= cap) {
    const d = new Date(t)
    const nextUtcMidnight = Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate() + 1)
    const segmentEnd = Math.min(nextUtcMidnight, end)
    if (!isUtcWeekend(d)) total += segmentEnd - t
    t = segmentEnd
  }
  return total
}

/** Whether a Quote taken at `asOf` is stale at `now`: more than two hours of
 *  UTC-weekday time since it was taken, and `now` not on a UTC weekend.
 *  Independent of the viewer's time zone. */
export function isQuoteStale(asOf: Date, now: Date): boolean {
  if (isUtcWeekend(now)) return false
  return utcWeekdayMsBetween(asOf, now, QUOTE_STALE_AFTER_MS) > QUOTE_STALE_AFTER_MS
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
    ? `Stale Quote: taken ${taken}, over 2 hours of weekday time old (its hourly refresh may be failing)`
    : `Quote taken ${taken}`
}
