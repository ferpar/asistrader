import type { DatedClose } from './types'
import { parseDateOnly } from '../../utils/dateOnly'

/**
 * The date of the Last Close: the session of the newest stored daily bar.
 * Stored bars are finished sessions only (ADR 0004), so the newest one is the
 * latest finished session. Null when there are no bars.
 */
export function lastCloseDate(datedCloses: readonly DatedClose[]): string | null {
  return datedCloses.length > 0 ? datedCloses[datedCloses.length - 1].date : null
}

/** "close 22 Dec", with the year when it isn't `now`'s ("close 30 Dec 2025"). */
export function formatLastCloseLabel(date: string, now = new Date()): string {
  const day = parseDateOnly(date)
  const text = day.toLocaleDateString('en-GB', {
    day: 'numeric',
    month: 'short',
    ...(day.getFullYear() !== now.getFullYear() && { year: 'numeric' }),
  })
  return `close ${text}`
}
