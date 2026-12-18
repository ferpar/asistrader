/**
 * Conviction: a user's own rating of an instrument, from -2 to +2, reached by
 * manual analysis (GLOSSARY.md). It belongs to the user and the instrument, so
 * it shows wherever that instrument appears. Each change is dated; the latest
 * counts, and clearing it is an entry with no value.
 */

export const CONVICTION_VALUES = [-2, -1, 0, 1, 2] as const

export type ConvictionValue = (typeof CONVICTION_VALUES)[number]

/** One dated entry; `value` null means the Conviction was cleared. */
export interface ConvictionEntry {
  value: ConvictionValue | null
  setAt: Date
}

/** An instrument's Conviction: the latest entry's value and every entry, newest first. */
export interface Conviction {
  symbol: string
  /** Null when cleared (or never set). */
  value: ConvictionValue | null
  setAt: Date | null
  history: ConvictionEntry[]
}

export function isConvictionValue(value: unknown): value is ConvictionValue {
  return CONVICTION_VALUES.includes(value as ConvictionValue)
}
