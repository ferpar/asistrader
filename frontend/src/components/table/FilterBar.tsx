import { useState, type FormEvent } from 'react'
import {
  describeThreshold,
  fromInputValue,
  toInputValue,
  type FilterField,
  type ThresholdFilter,
  type ThresholdOp,
} from './rowFilters'
import type { RowFilterState } from './useRowFilters'
import styles from './FilterBar.module.css'

interface Draft {
  field: string
  op: ThresholdOp
  text: string
}

/** Which chip is being edited: an existing one (by index) or a new one. */
type Editing = { index: number | 'new'; draft: Draft } | null

/**
 * A table's filter bar, for the table toolbar: a text search on ticker or
 * name, one chip per threshold filter (click to edit, × to remove), "+ Filter"
 * to add one, and "N of M" while anything is filtered. Chips combine with AND.
 */
export function FilterBar<R>({
  state,
  total,
  searchLabel = 'Search ticker or name',
}: {
  state: RowFilterState<R>
  total: number
  /** The search box's placeholder and label: what its text is matched against. */
  searchLabel?: string
}) {
  const { filters, setFilters, fields, matching, active } = state
  const [editing, setEditing] = useState<Editing>(null)
  const fieldOf = (key: string) => fields.find((f) => f.key === key)

  const startNew = () =>
    setEditing({ index: 'new', draft: { field: fields[0].key, op: '>', text: '' } })

  const startEdit = (index: number, t: ThresholdFilter, field: FilterField<R>) =>
    setEditing({ index, draft: { field: t.field, op: t.op, text: toInputValue(t.value, field) } })

  const remove = (index: number) => {
    setFilters({ ...filters, thresholds: filters.thresholds.filter((_, i) => i !== index) })
    setEditing(null)
  }

  const apply = (threshold: ThresholdFilter) => {
    const thresholds =
      editing?.index === 'new' || editing === null
        ? [...filters.thresholds, threshold]
        : filters.thresholds.map((t, i) => (i === editing.index ? threshold : t))
    setFilters({ ...filters, thresholds })
    setEditing(null)
  }

  return (
    <div className={styles.filterBar} role="group" aria-label="Filters">
      <input
        type="search"
        className={styles.search}
        placeholder={searchLabel}
        aria-label={searchLabel}
        value={filters.search}
        onChange={(e) => setFilters({ ...filters, search: e.target.value })}
      />
      {filters.thresholds.map((t, i) => {
        const field = fieldOf(t.field)
        if (!field) return null
        if (editing?.index === i) {
          return (
            <ThresholdEditor
              key={i}
              fields={fields}
              draft={editing.draft}
              onDraft={(draft) => setEditing({ index: i, draft })}
              onApply={apply}
              onCancel={() => setEditing(null)}
            />
          )
        }
        const text = describeThreshold(t, field)
        return (
          <span key={i} className={styles.chip}>
            <button
              type="button"
              className={styles.chipLabel}
              aria-label={`Edit filter ${text}`}
              onClick={() => startEdit(i, t, field)}
            >
              {text}
            </button>
            <button
              type="button"
              className={styles.chipRemove}
              aria-label={`Remove filter ${text}`}
              onClick={() => remove(i)}
            >
              ×
            </button>
          </span>
        )
      })}
      {editing?.index === 'new' ? (
        <ThresholdEditor
          fields={fields}
          draft={editing.draft}
          onDraft={(draft) => setEditing({ index: 'new', draft })}
          onApply={apply}
          onCancel={() => setEditing(null)}
        />
      ) : (
        <button type="button" className={styles.addButton} onClick={startNew}>
          + Filter
        </button>
      )}
      {active && (
        <span className={styles.count} aria-live="polite" title="Rows matching the filters">
          {matching.length} of {total}
        </span>
      )}
    </div>
  )
}

/** Pick a column, `>` or `<`, and a value; Apply saves the chip. */
function ThresholdEditor<R>({
  fields,
  draft,
  onDraft,
  onApply,
  onCancel,
}: {
  fields: readonly FilterField<R>[]
  draft: Draft
  onDraft: (draft: Draft) => void
  onApply: (threshold: ThresholdFilter) => void
  onCancel: () => void
}) {
  const field = fields.find((f) => f.key === draft.field) ?? fields[0]
  const value = fromInputValue(draft.text, field)

  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (value !== null) onApply({ field: field.key, op: draft.op, value })
  }

  return (
    <form
      className={styles.editor}
      aria-label="Edit filter"
      onSubmit={submit}
      onKeyDown={(e) => e.key === 'Escape' && onCancel()}
    >
      <select
        aria-label="Filter column"
        value={field.key}
        onChange={(e) => onDraft({ ...draft, field: e.target.value })}
      >
        {fields.map((f) => (
          <option key={f.key} value={f.key}>
            {f.label}
          </option>
        ))}
      </select>
      <select
        aria-label="Comparison"
        value={draft.op}
        onChange={(e) => onDraft({ ...draft, op: e.target.value as ThresholdOp })}
      >
        <option value=">">&gt;</option>
        <option value="<">&lt;</option>
      </select>
      <input
        type="number"
        step="any"
        className={styles.value}
        aria-label={field.percent ? 'Threshold (%)' : 'Threshold'}
        value={draft.text}
        autoFocus
        onChange={(e) => onDraft({ ...draft, text: e.target.value })}
      />
      {field.percent && <span className={styles.unit}>%</span>}
      <button type="submit" disabled={value === null}>
        Apply
      </button>
      <button type="button" onClick={onCancel}>
        Cancel
      </button>
    </form>
  )
}
