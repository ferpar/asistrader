import { matchesText } from '../../domain/radar/filterSort'
import type { TickerIndicators } from '../../domain/radar/types'
import { MEASURE_COLUMNS } from './measureColumns'

/**
 * Row filters for the measure tables (Holdings, Basket ranking, Basket
 * members): threshold chips on numeric columns ("Momentum > 0", "RSI < 70"),
 * "is one of" chips on categorical columns ("Market: ES, US"), combined with
 * AND, plus a text search on ticker or name. The text search is the Radar's
 * (`matchesText`); the thresholds read the same per-ticker indicator values
 * as the shared measure columns.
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

/** One "is one of" chip: keep rows whose `field` values all lie within `values`. */
export interface ChoiceFilter {
  /** A choice field's key. */
  field: string
  /** The selected values (never empty). */
  values: string[]
}

export interface RowFilters {
  thresholds: ThresholdFilter[]
  choices: ChoiceFilter[]
  search: string
}

export const EMPTY_ROW_FILTERS: RowFilters = { thresholds: [], choices: [], search: '' }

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

/**
 * A categorical column a table lets you filter with "is one of". A row may
 * have several values (a Basket's Markets) or none (unknown); see
 * `matchesChoice`.
 */
export interface ChoiceField<R> {
  key: string
  label: string
  /** The row's known values; empty when unknown. */
  values: (row: R) => readonly string[]
  /** How a value reads in the picker and on the chip; the value itself by default. */
  labelOf?: (value: string) => string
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
  return filters.thresholds.length > 0 || filters.choices.length > 0 || filters.search.trim() !== ''
}

/** A missing (or non-finite) value never matches a threshold. */
export function matchesThreshold(value: number | null, filter: ThresholdFilter): boolean {
  if (value === null || !Number.isFinite(value)) return false
  return filter.op === '>' ? value > filter.value : value < filter.value
}

/**
 * A row matches "is one of" when it has at least one known value and every
 * one of them is selected: a Basket listed in Spain and the US matches
 * "ES, US" but not "ES" alone. Unknown values (a member without a Market)
 * are left out, and a row with none never matches.
 */
export function matchesChoice(values: readonly string[], filter: ChoiceFilter): boolean {
  if (values.length === 0) return false
  const selected = new Set(filter.values)
  return values.every((v) => selected.has(v))
}

/** The distinct values of a choice field across `rows`, ordered by how they read. */
export function choiceOptions<R>(rows: readonly R[], field: ChoiceField<R>): string[] {
  const values = new Set(rows.flatMap((row) => field.values(row)))
  const label = field.labelOf ?? ((v: string) => v)
  return [...values].sort((a, b) => label(a).localeCompare(label(b)))
}

/**
 * The rows matching every threshold, every "is one of" filter and the text
 * search, in their original order. A filter on a field the table doesn't
 * offer is ignored.
 */
export function filterRows<R>(
  rows: readonly R[],
  filters: RowFilters,
  fields: readonly FilterField<R>[],
  textOf: (row: R) => readonly (string | null | undefined)[],
  choiceFields: readonly ChoiceField<R>[] = [],
): R[] {
  if (!hasActiveFilters(filters)) return [...rows]
  const byKey = new Map(fields.map((f) => [f.key, f]))
  const choiceByKey = new Map(choiceFields.map((f) => [f.key, f]))
  const checks = [
    ...filters.thresholds.flatMap((t) => {
      const field = byKey.get(t.field)
      return field ? [(row: R) => matchesThreshold(field.value(row), t)] : []
    }),
    ...filters.choices.flatMap((c) => {
      const field = choiceByKey.get(c.field)
      return field ? [(row: R) => matchesChoice(field.values(row), c)] : []
    }),
  ]
  return rows.filter(
    (row) => matchesText(filters.search, textOf(row)) && checks.every((check) => check(row)),
  )
}

/** A threshold as the chip reads it: "RSI < 70", "Momentum > 5.00%". */
export function describeThreshold<R>(filter: ThresholdFilter, field: FilterField<R>): string {
  return `${field.label} ${filter.op} ${field.format(filter.value)}`
}

/** Selected values shown on a chip before the rest are counted ("+2"). */
export const CHOICE_CHIP_VALUES = 3

/** An "is one of" filter as the chip reads it: "Market: Spain, United States", "Kind: Curated". */
export function describeChoice<R>(filter: ChoiceFilter, field: ChoiceField<R>): string {
  const label = field.labelOf ?? ((v: string) => v)
  const shown = filter.values.slice(0, CHOICE_CHIP_VALUES).map(label).join(', ')
  const rest = filter.values.length - CHOICE_CHIP_VALUES
  return `${field.label}: ${shown}${rest > 0 ? ` +${rest}` : ''}`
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
 * number; an "is one of" filter must name one of `choiceKeys` and select at
 * least one string; anything else (unknown field, malformed entry, wrong
 * shape) is dropped rather than failing the table.
 */
export function parseRowFilters(
  raw: unknown,
  fieldKeys: ReadonlySet<string>,
  choiceKeys: ReadonlySet<string> = new Set(),
): RowFilters {
  if (typeof raw !== 'object' || raw === null || Array.isArray(raw)) return EMPTY_ROW_FILTERS
  const { thresholds, choices, search } = raw as Record<string, unknown>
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
  const validChoices = Array.isArray(choices)
    ? choices.flatMap((c): ChoiceFilter[] => {
        if (typeof c !== 'object' || c === null) return []
        const { field, values } = c as Record<string, unknown>
        if (typeof field !== 'string' || !choiceKeys.has(field)) return []
        if (!Array.isArray(values)) return []
        const strings = values.filter((v): v is string => typeof v === 'string')
        return strings.length > 0 ? [{ field, values: strings }] : []
      })
    : []
  return { thresholds: valid, choices: validChoices, search: typeof search === 'string' ? search : '' }
}
