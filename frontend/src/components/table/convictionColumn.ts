import { fmtConviction } from '../../domain/conviction/format'
import type { ConvictionValue } from '../../domain/conviction/types'
import type { FilterField } from './rowFilters'

/**
 * The Conviction column shared by the Holdings and Basket members tables: the
 * user's own −2…+2 rating of the instrument, edited inline (ConvictionCell).
 * Its key is both the sort key and the filter field's key.
 */

export const CONVICTION_KEY = 'conviction'
export const CONVICTION_LABEL = 'Conviction'
export const CONVICTION_TITLE =
  'Your own rating of the instrument, −2 to +2, the same wherever it appears. Hover a value for its history'

/** Conviction as a filter field ("Conviction > 0"); none never matches a threshold. */
export function convictionField<R>(valueOf: (row: R) => ConvictionValue | null): FilterField<R> {
  return {
    key: CONVICTION_KEY,
    label: CONVICTION_LABEL,
    value: valueOf,
    format: (v) => (Number.isInteger(v) && v >= -2 && v <= 2 ? fmtConviction(v as ConvictionValue) : String(v)),
  }
}
