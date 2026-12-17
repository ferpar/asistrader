import type { ReactNode } from 'react'
import type { TableDocking } from './useTableDocking'
import styles from './TableToolbar.module.css'

/**
 * The row of controls above a table. Each table puts its own controls in as
 * children (the dock toggles, and whatever else it offers), so every table's
 * options sit in the same place and look the same.
 */
export function TableToolbar({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className={styles.toolbar} role="group" aria-label={label}>
      {children}
    </div>
  )
}

/** A labelled checkbox for the toolbar. */
export function ToolbarToggle({
  label,
  checked,
  onChange,
  title,
}: {
  label: string
  checked: boolean
  onChange: (checked: boolean) => void
  title?: string
}) {
  return (
    <label className={styles.toggle} title={title}>
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      {label}
    </label>
  )
}

/** "Dock header" and "Dock columns". Hidden on phones, where nothing docks. */
export function DockToggles({ docking }: { docking: TableDocking }) {
  return (
    <span className={styles.dockToggles}>
      <ToolbarToggle
        label="Dock header"
        checked={docking.header}
        onChange={docking.setHeader}
        title="Keep the header row in view while the table scrolls down"
      />
      <ToolbarToggle
        label="Dock columns"
        checked={docking.columns}
        onChange={docking.setColumns}
        title="Keep the leading columns in view while the table scrolls sideways"
      />
    </span>
  )
}
