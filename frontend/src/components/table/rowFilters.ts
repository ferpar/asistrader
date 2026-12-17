import { matchesText } from '../../domain/radar/filterSort'
import type { TickerIndicators } from '../../domain/radar/types'
import { MEASURE_COLUMNS } from './measureColumns'

/**
 * Row filters for the measure tables (Holdings, Basket ranking, Basket
 * members): threshold chips on numeric columns ("Momentum > 0", "RSI < 70"),
 * combined with AND, plus a text search on ticker or name. The text search is
 * the Radar's (`matchesText`); the thresholds read the same per-ticker
 * indicator values as the shared measure columns.
 */

export type ThresholdOp = '>' | '<'

/** One chip: keep rows whose `field` value is strictly above/below `value`. */
export interface ThresholdFilter {
  /** A filterable field's key (a measure key, or a table's own numeric column). */
  field: string
  op: ThresholdOp
  /** In the field's own units (a fraction for percentage fields: 5% is 0.05). */
  value: number
}

export interface RowFilters {
  thresholds: ThresholdFilter[]
  search: string
}

export const EMPTY_ROW_FILTERS: RowFilters = { thresholds: [], search: '' }

/** A numeric column a table lets you filter on. */
export interface FilterField<R> {
  key: string
  label: string
  /** Null when the row has no value (not measured, too little history). */
  value: (row: R) => number | null
  /** Shows a threshold the way the column shows its values. */
  format: (value: number) => string
  /** A fraction shown as a percentage: the threshold is typed in percent. */
  percent?: boolean
}

/** The shared measure columns as filter fields, reading each row's indicator set. */
export function measureFields<R>(
  indicatorsOf: (row: R) => TickerIndicators | undefined,
): FilterField<R>[] {
  return MEASURE_COLUMNS.map((c) => ({
    key: c.key,
    label: c.label,
    format: c.format,
    percent: c.percent,
    value: (row: R) => {
      const ind = indicatorsOf(row)
      return ind ? c.value(ind) : null
    },
  }))
}

/** Whether any filter narrows the rows. */
export function hasActiveFilters(filters: RowFilters): boolean {
  return filters.thresholds.length > 0 || filters.search.trim() !== ''
}

/** A missing (or non-finite) value never matches a threshold. */
export function matchesThreshold(value: number | null, filter: ThresholdFilter): boolean {
  if (value === null || !Number.isFinite(value)) return false
  return filter.op === '>' ? value > filter.value : value < filter.value
}

/**
 * The rows matching every threshold and the text search, in their original
 * order. A threshold on a field the table doesn't offer is ignored.
 */
export function filterRows<R>(
  rows: readonly R[],
  filters: RowFilters,
  fields: readonly FilterField<R>[],
  textOf: (row: R) => readonly (string | null | undefined)[],
): R[] {
  if (!hasActiveFilters(filters)) return [...rows]
  const byKey = new Map(fields.map((f) => [f.key, f]))
  const checks = filters.thresholds.flatMap((t) => {
    const field = byKey.get(t.field)
    return field ? [(row: R) => matchesThreshold(field.value(row), t)] : []
  })
  return rows.filter(
    (row) => matchesText(filters.search, textOf(row)) && checks.every((check) => check(row)),
  )
}

/** A threshold as the chip reads it: "RSI < 70", "Momentum > 5.00%". */
export function describeThreshold<R>(filter: ThresholdFilter, field: FilterField<R>): string {
  return `${field.label} ${filter.op} ${field.format(filter.value)}`
}

/** The number typed for a threshold (percent for percentage fields), without float noise. */
export function toInputValue<R>(value: number, field: FilterField<R>): string {
  return String(Number((field.percent ? value * 100 : value).toPrecision(12)))
}

/** The stored threshold for a typed number, or null when it isn't one. */
export function fromInputValue<R>(text: string, field: FilterField<R>): number | null {
  if (text.trim() === '') return null
  const n = Number(text)
  if (!Number.isFinite(n)) return null
  return field.percent ? n / 100 : n
}

/**
 * Filters read back from storage, keeping only what is still valid: a
 * threshold must name one of `fieldKeys`, use `>` or `<` and hold a finite
 * number; anything else (unknown field, malformed entry, wrong shape) is
 * dropped rather than failing the table.
 */
export function parseRowFilters(raw: unknown, fieldKeys: ReadonlySet<string>): RowFilters {
  if (typeof raw !== 'object' || raw === null || Array.isArray(raw)) return EMPTY_ROW_FILTERS
  const { thresholds, search } = raw as Record<string, unknown>
  const valid = Array.isArray(thresholds)
    ? thresholds.flatMap((t): ThresholdFilter[] => {
        if (typeof t !== 'object' || t === null) return []
        const { field, op, value } = t as Record<string, unknown>
        if (typeof field !== 'string' || !fieldKeys.has(field)) return []
        if (op !== '>' && op !== '<') return []
        if (typeof value !== 'number' || !Number.isFinite(value)) return []
        return [{ field, op, value }]
      })
    : []
  return { thresholds: valid, search: typeof search === 'string' ? search : '' }
}
