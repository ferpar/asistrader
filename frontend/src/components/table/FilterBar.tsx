import { Fragment, useState, type FormEvent } from 'react'
import {
  describeChoice,
  describeThreshold,
  fromInputValue,
  toInputValue,
  type ChoiceField,
  type ChoiceFilter,
  type FilterField,
  type ThresholdFilter,
  type ThresholdOp,
} from './rowFilters'
import type { RowFilterState } from './useRowFilters'
import styles from './FilterBar.module.css'

/**
 * What the editor holds: the column, and either a threshold (`op`, `text`)
 * or an "is one of" selection (`values`), depending on the column's kind.
 */
interface Draft {
  field: string
  op: ThresholdOp
  text: string
  values: string[]
}

/** Which chip is being edited: an existing threshold or choice (by index), or a new one. */
type Target = { kind: 'threshold' | 'choice'; index: number } | 'new'
type Editing = { target: Target; draft: Draft } | null

const isTarget = (editing: Editing, kind: 'threshold' | 'choice', index: number) =>
  editing !== null && editing.target !== 'new' && editing.target.kind === kind && editing.target.index === index

/**
 * A table's filter bar, for the table toolbar: a text search on ticker or
 * name, one chip per filter (a threshold such as "RSI < 70", or "is one of"
 * such as "Market: Spain, United States"; click to edit, × to remove),
 * "+ Filter" to add one, and "N of M" while anything is filtered. Chips
 * combine with AND.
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
  const { filters, setFilters, fields, choiceFields, optionsOf, matching, active } = state
  const [editing, setEditing] = useState<Editing>(null)
  const fieldOf = (key: string) => fields.find((f) => f.key === key)
  const choiceFieldOf = (key: string) => choiceFields.find((f) => f.key === key)
  const firstKey = fields[0]?.key ?? choiceFields[0]?.key

  const startNew = () =>
    firstKey !== undefined &&
    setEditing({ target: 'new', draft: { field: firstKey, op: '>', text: '', values: [] } })

  const startEditThreshold = (index: number, t: ThresholdFilter, field: FilterField<R>) =>
    setEditing({
      target: { kind: 'threshold', index },
      draft: { field: t.field, op: t.op, text: toInputValue(t.value, field), values: [] },
    })

  const startEditChoice = (index: number, c: ChoiceFilter) =>
    setEditing({
      target: { kind: 'choice', index },
      draft: { field: c.field, op: '>', text: '', values: c.values },
    })

  const removeThreshold = (index: number) => {
    setFilters({ ...filters, thresholds: filters.thresholds.filter((_, i) => i !== index) })
    setEditing(null)
  }

  const removeChoice = (index: number) => {
    setFilters({ ...filters, choices: filters.choices.filter((_, i) => i !== index) })
    setEditing(null)
  }

  /** Saves the edited chip; editing one kind of chip into the other moves it between lists. */
  const apply = (filter: { threshold: ThresholdFilter } | { choice: ChoiceFilter }) => {
    const target = editing?.target ?? 'new'
    const thresholds = filters.thresholds.filter(
      (_, i) => target === 'new' || target.kind !== 'threshold' || i !== target.index,
    )
    const choices = filters.choices.filter(
      (_, i) => target === 'new' || target.kind !== 'choice' || i !== target.index,
    )
    const at = (kind: 'threshold' | 'choice', length: number) =>
      target !== 'new' && target.kind === kind ? target.index : length
    if ('threshold' in filter) thresholds.splice(at('threshold', thresholds.length), 0, filter.threshold)
    else choices.splice(at('choice', choices.length), 0, filter.choice)
    setFilters({ ...filters, thresholds, choices })
    setEditing(null)
  }

  const editor = (target: Target, draft: Draft) => (
    <FilterEditor
      fields={fields}
      choiceFields={choiceFields}
      optionsOf={optionsOf}
      draft={draft}
      onDraft={(next) => setEditing({ target, draft: next })}
      onApply={apply}
      onCancel={() => setEditing(null)}
    />
  )

  const chip = (text: string, onEdit: () => void, onRemove: () => void, key: string) => (
    <span key={key} className={styles.chip}>
      <button type="button" className={styles.chipLabel} aria-label={`Edit filter ${text}`} onClick={onEdit}>
        {text}
      </button>
      <button type="button" className={styles.chipRemove} aria-label={`Remove filter ${text}`} onClick={onRemove}>
        ×
      </button>
    </span>
  )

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
      {filters.choices.map((c, i) => {
        const field = choiceFieldOf(c.field)
        if (!field) return null
        if (isTarget(editing, 'choice', i)) return <Fragment key={`c${i}`}>{editor(editing!.target, editing!.draft)}</Fragment>
        return chip(describeChoice(c, field), () => startEditChoice(i, c), () => removeChoice(i), `c${i}`)
      })}
      {filters.thresholds.map((t, i) => {
        const field = fieldOf(t.field)
        if (!field) return null
        if (isTarget(editing, 'threshold', i)) return <Fragment key={`t${i}`}>{editor(editing!.target, editing!.draft)}</Fragment>
        return chip(
          describeThreshold(t, field),
          () => startEditThreshold(i, t, field),
          () => removeThreshold(i),
          `t${i}`,
        )
      })}
      {editing?.target === 'new' ? (
        editor('new', editing.draft)
      ) : (
        firstKey !== undefined && (
          <button type="button" className={styles.addButton} onClick={startNew}>
            + Filter
          </button>
        )
      )}
      {active && (
        <span className={styles.count} aria-live="polite" title="Rows matching the filters">
          {matching.length} of {total}
        </span>
      )}
    </div>
  )
}

/**
 * Pick a column; for a numeric one, `>` or `<` and a value; for a categorical
 * one, the values to keep. Apply saves the chip.
 */
function FilterEditor<R>({
  fields,
  choiceFields,
  optionsOf,
  draft,
  onDraft,
  onApply,
  onCancel,
}: {
  fields: readonly FilterField<R>[]
  choiceFields: readonly ChoiceField<R>[]
  optionsOf: (key: string) => string[]
  draft: Draft
  onDraft: (draft: Draft) => void
  onApply: (filter: { threshold: ThresholdFilter } | { choice: ChoiceFilter }) => void
  onCancel: () => void
}) {
  const choiceField = choiceFields.find((f) => f.key === draft.field)
  const field = choiceField ? undefined : (fields.find((f) => f.key === draft.field) ?? fields[0])
  const value = field ? fromInputValue(draft.text, field) : null
  const canApply = choiceField ? draft.values.length > 0 : value !== null

  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (choiceField && draft.values.length > 0) {
      // keep the picker's order, not the clicking order
      const order = optionsOf(choiceField.key)
      const values = [...draft.values].sort((a, b) => order.indexOf(a) - order.indexOf(b))
      onApply({ choice: { field: choiceField.key, values } })
    } else if (field && value !== null) {
      onApply({ threshold: { field: field.key, op: draft.op, value } })
    }
  }

  const toggle = (v: string) =>
    onDraft({
      ...draft,
      values: draft.values.includes(v) ? draft.values.filter((x) => x !== v) : [...draft.values, v],
    })

  const option = (f: { key: string; label: string }) => (
    <option key={f.key} value={f.key}>
      {f.label}
    </option>
  )

  return (
    <form
      className={styles.editor}
      aria-label="Edit filter"
      onSubmit={submit}
      onKeyDown={(e) => e.key === 'Escape' && onCancel()}
    >
      <select
        aria-label="Filter column"
        value={choiceField?.key ?? field?.key}
        onChange={(e) => onDraft({ ...draft, field: e.target.value, values: [] })}
      >
        {choiceFields.length > 0 && fields.length > 0 ? (
          <>
            <optgroup label="Is one of">{choiceFields.map(option)}</optgroup>
            <optgroup label="Threshold">{fields.map(option)}</optgroup>
          </>
        ) : (
          [...choiceFields, ...fields].map(option)
        )}
      </select>
      {choiceField ? (
        <fieldset className={styles.choices} aria-label={`${choiceField.label} values`}>
          {optionsOf(choiceField.key).map((v) => (
            <label key={v} className={styles.choice}>
              <input type="checkbox" checked={draft.values.includes(v)} onChange={() => toggle(v)} />
              {(choiceField.labelOf ?? ((x: string) => x))(v)}
            </label>
          ))}
        </fieldset>
      ) : (
        field && (
          <>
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
          </>
        )
      )}
      <button type="submit" disabled={!canApply}>
        Apply
      </button>
      <button type="button" onClick={onCancel}>
        Cancel
      </button>
    </form>
  )
}
