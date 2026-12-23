import type { DatedClose } from './types'
import { formatDayMonth, parseDateOnly } from '../../utils/dateOnly'

/** The close of an instrument's latest finished session, with that session's date. */
export interface LastClose {
  close: number
  /** YYYY-MM-DD. */
  date: string
}

/**
 * The Last Close: the newest stored daily bar. Stored bars are finished
 * sessions only (ADR 0004), so the newest one is the latest finished session.
 * It is the same close as the indicators' `currentPrice`. Null without bars.
 */
export function lastClose(datedCloses: readonly DatedClose[]): LastClose | null {
  if (datedCloses.length === 0) return null
  const { close, date } = datedCloses[datedCloses.length - 1]
  return { close, date }
}

/** "close 22 Dec", with the year when it isn't `now`'s ("close 30 Dec 2025"). */
export function formatLastCloseLabel(date: string, now = new Date()): string {
  return `close ${formatDayMonth(parseDateOnly(date), now)}`
}
