import type { ConvictionEntry, ConvictionValue } from './types'
import { formatDayMonth } from '../../utils/dateOnly'

/** "+2", "+1", "0", "−1", "−2"; "—" for none. */
export function fmtConviction(value: ConvictionValue | null): string {
  if (value === null) return '—'
  if (value > 0) return `+${value}`
  if (value < 0) return `−${-value}`
  return '0'
}

/** How a Conviction is coloured, red (−2) to green (+2). */
export type ConvictionTone =
  | 'strongNegative'
  | 'negative'
  | 'neutral'
  | 'positive'
  | 'strongPositive'
  | 'none'

const TONES: Record<ConvictionValue, ConvictionTone> = {
  [-2]: 'strongNegative',
  [-1]: 'negative',
  0: 'neutral',
  1: 'positive',
  2: 'strongPositive',
}

export function convictionTone(value: ConvictionValue | null): ConvictionTone {
  return value === null ? 'none' : TONES[value]
}

const label = (value: ConvictionValue | null) => (value === null ? 'none' : fmtConviction(value))

/**
 * The dated history, newest first, as one line:
 * "+1 since 3 Dec · was −1 from 12 Nov".
 */
export function describeConvictionHistory(history: readonly ConvictionEntry[], now = new Date()): string {
  if (history.length === 0) return 'No Conviction set'
  return history
    .map((entry, i) =>
      i === 0
        ? `${label(entry.value)} since ${formatDayMonth(entry.setAt, now)}`
        : `was ${label(entry.value)} from ${formatDayMonth(entry.setAt, now)}`,
    )
    .join(' · ')
}
