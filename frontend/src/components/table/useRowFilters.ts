import { useEffect, useMemo, useState } from 'react'
import {
  EMPTY_ROW_FILTERS,
  filterRows,
  hasActiveFilters,
  parseRowFilters,
  type FilterField,
  type RowFilters,
} from './rowFilters'

/** Where a table's filters are saved: `asistrader:table:<tableKey>:filters`. */
export const rowFiltersStorageKey = (tableKey: string) => `asistrader:table:${tableKey}:filters`

function load(storageKey: string, fieldKeys: ReadonlySet<string>): RowFilters {
  try {
    const raw = localStorage.getItem(storageKey)
    return raw === null ? EMPTY_ROW_FILTERS : parseRowFilters(JSON.parse(raw), fieldKeys)
  } catch {
    // unreadable storage or malformed JSON: start unfiltered
    return EMPTY_ROW_FILTERS
  }
}

export interface RowFilterState<R> {
  filters: RowFilters
  setFilters: (filters: RowFilters) => void
  fields: readonly FilterField<R>[]
  /** The rows that match, in their original order (sort them afterwards). */
  matching: R[]
  /** Whether any filter narrows the rows. */
  active: boolean
}

/**
 * A table's threshold filters and text search, saved per table (`tableKey`)
 * across reloads, and the rows they keep. Filters on fields the table no
 * longer offers are dropped when read back.
 */
export function useRowFilters<R>(
  tableKey: string,
  rows: readonly R[],
  fields: readonly FilterField<R>[],
  textOf: (row: R) => readonly (string | null | undefined)[],
): RowFilterState<R> {
  const storageKey = rowFiltersStorageKey(tableKey)
  const fieldKeys = useMemo(() => new Set(fields.map((f) => f.key)), [fields])
  const [filters, setFilters] = useState<RowFilters>(() => load(storageKey, fieldKeys))

  useEffect(() => {
    try {
      localStorage.setItem(storageKey, JSON.stringify(filters))
    } catch {
      // non-fatal: the filters just won't survive a reload
    }
  }, [storageKey, filters])

  const matching = useMemo(
    () => filterRows(rows, filters, fields, textOf),
    [rows, filters, fields, textOf],
  )
  return { filters, setFilters, fields, matching, active: hasActiveFilters(filters) }
}
