import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  choiceOptions,
  EMPTY_ROW_FILTERS,
  filterRows,
  hasActiveFilters,
  parseRowFilters,
  type ChoiceField,
  type FilterField,
  type RowFilters,
} from './rowFilters'

/** Where a table's filters are saved: `asistrader:table:<tableKey>:filters`. */
export const rowFiltersStorageKey = (tableKey: string) => `asistrader:table:${tableKey}:filters`

function load(storageKey: string, fieldKeys: ReadonlySet<string>, choiceKeys: ReadonlySet<string>): RowFilters {
  try {
    const raw = localStorage.getItem(storageKey)
    return raw === null ? EMPTY_ROW_FILTERS : parseRowFilters(JSON.parse(raw), fieldKeys, choiceKeys)
  } catch {
    // unreadable storage or malformed JSON: start unfiltered
    return EMPTY_ROW_FILTERS
  }
}

export interface RowFilterState<R> {
  filters: RowFilters
  setFilters: (filters: RowFilters) => void
  fields: readonly FilterField<R>[]
  choiceFields: readonly ChoiceField<R>[]
  /** A choice field's values across every row (not just the matching ones), ordered by label. */
  optionsOf: (key: string) => string[]
  /** The rows that match, in their original order (sort them afterwards). */
  matching: R[]
  /** Whether any filter narrows the rows. */
  active: boolean
}

const NO_CHOICE_FIELDS: readonly ChoiceField<unknown>[] = []

/**
 * A table's threshold filters, "is one of" filters and text search, saved per
 * table (`tableKey`) across reloads, and the rows they keep. Filters on
 * fields the table no longer offers are dropped when read back.
 */
export function useRowFilters<R>(
  tableKey: string,
  rows: readonly R[],
  fields: readonly FilterField<R>[],
  textOf: (row: R) => readonly (string | null | undefined)[],
  choiceFields: readonly ChoiceField<R>[] = NO_CHOICE_FIELDS,
): RowFilterState<R> {
  const storageKey = rowFiltersStorageKey(tableKey)
  const fieldKeys = useMemo(() => new Set(fields.map((f) => f.key)), [fields])
  const choiceKeys = useMemo(() => new Set(choiceFields.map((f) => f.key)), [choiceFields])
  const [filters, setFilters] = useState<RowFilters>(() => load(storageKey, fieldKeys, choiceKeys))

  useEffect(() => {
    try {
      localStorage.setItem(storageKey, JSON.stringify(filters))
    } catch {
      // non-fatal: the filters just won't survive a reload
    }
  }, [storageKey, filters])

  const matching = useMemo(
    () => filterRows(rows, filters, fields, textOf, choiceFields),
    [rows, filters, fields, textOf, choiceFields],
  )
  const options = useMemo(
    () => new Map(choiceFields.map((f) => [f.key, choiceOptions(rows, f)])),
    [rows, choiceFields],
  )
  const optionsOf = useCallback((key: string) => options.get(key) ?? [], [options])
  return {
    filters,
    setFilters,
    fields,
    choiceFields,
    optionsOf,
    matching,
    active: hasActiveFilters(filters),
  }
}
