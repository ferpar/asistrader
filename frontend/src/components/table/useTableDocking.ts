import { usePersistedBoolean } from '../../hooks/usePersistedBoolean'
import sticky from './StickyColumns.module.css'

export interface TableDocking {
  /** Dock header: the header row stays in view while the table scrolls down. */
  header: boolean
  setHeader: (header: boolean) => void
  /** Dock columns: the leading columns stay in view while the table scrolls sideways. */
  columns: boolean
  setColumns: (columns: boolean) => void
  /** Class for the table's scrolling box: with Dock header on, it scrolls
   *  vertically too and its header row sticks to its top. */
  boxClassName: string
}

/**
 * A table's Dock header and Dock columns toggles, both on by default and
 * saved per table (`tableKey`) across reloads.
 */
export function useTableDocking(tableKey: string): TableDocking {
  const [header, setHeader] = usePersistedBoolean(`table:${tableKey}:dockHeader`, true)
  const [columns, setColumns] = usePersistedBoolean(`table:${tableKey}:dockColumns`, true)
  return {
    header,
    setHeader,
    columns,
    setColumns,
    boxClassName: header ? sticky.dockHeader : '',
  }
}
