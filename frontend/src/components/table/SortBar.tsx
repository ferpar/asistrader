import { Fragment } from 'react'
import type { SortTerm } from '../../hooks/useMultiSort'
import styles from './SortBar.module.css'

/** The part of `useMultiSort` the sort bar drives. */
export interface SortBarCtl<K extends string> {
  terms: SortTerm<K>[]
  flip: (key: K) => void
  remove: (key: K) => void
  move: (key: K, delta: -1 | 1) => void
}

export const SORT_BAR_HINT = 'Shift-click a header to add a level'

const DIR_NAME = { asc: 'ascending', desc: 'descending' } as const

/**
 * The table's active sort levels as chips in priority order, e.g.
 * `Momentum ▼ › RSI ▲`. Clicking a chip flips its direction, × removes it,
 * ← / → move it up or down the priority. It edits the same sort the headers
 * do, so the two always agree. With at most one level it hints at shift-click.
 */
export function SortBar<K extends string>({
  sort,
  labels,
}: {
  sort: SortBarCtl<K>
  /** Each sortable column's name, as its header shows it. */
  labels: Record<K, string>
}) {
  const { terms } = sort
  const multi = terms.length > 1
  return (
    <div className={styles.bar} role="group" aria-label="Sort order">
      <span className={styles.caption}>Sort</span>
      {terms.length === 0 && <span className={styles.none}>none</span>}
      {terms.map(({ key, dir }, i) => {
        const label = labels[key]
        return (
          <Fragment key={key}>
            {i > 0 && (
              <span className={styles.separator} aria-hidden="true">
                ›
              </span>
            )}
            <span className={styles.chip} data-testid="sort-chip">
              {multi && (
                <button
                  type="button"
                  className={styles.chipButton}
                  onClick={() => sort.move(key, -1)}
                  disabled={i === 0}
                  aria-label={`Move ${label} up the sort`}
                  title="Sort by this earlier"
                >
                  ←
                </button>
              )}
              <button
                type="button"
                className={styles.chipLabel}
                onClick={() => sort.flip(key)}
                aria-label={`${label}, ${DIR_NAME[dir]}: flip`}
                title="Flip the direction"
              >
                {label} <span className={styles.arrow}>{dir === 'asc' ? '▲' : '▼'}</span>
              </button>
              {multi && (
                <button
                  type="button"
                  className={styles.chipButton}
                  onClick={() => sort.move(key, 1)}
                  disabled={i === terms.length - 1}
                  aria-label={`Move ${label} down the sort`}
                  title="Sort by this later"
                >
                  →
                </button>
              )}
              <button
                type="button"
                className={styles.chipButton}
                onClick={() => sort.remove(key)}
                aria-label={`Remove ${label} from the sort`}
                title="Stop sorting by this"
              >
                ×
              </button>
            </span>
          </Fragment>
        )
      })}
      {!multi && <span className={styles.hint}>{SORT_BAR_HINT}</span>}
    </div>
  )
}
