import type { TickerIndicators } from '../../domain/radar/types'
import signStyles from '../portfolio/signClass.module.css'
import { SortableTh, type SortCtl } from './SortableTh'
import { MEASURE_COLUMNS, type MeasureKey, type MeasureTone } from './measureColumns'
import styles from './MeasureCells.module.css'

const TONE_CLASS: Record<MeasureTone, string> = {
  positive: signStyles.pos,
  negative: signStyles.neg,
  neutral: '',
}

/** The sortable headers of the shared measure columns, in their shared order. */
export function MeasureHeaders<K extends string>({
  sort,
  className,
}: {
  sort: SortCtl<K | MeasureKey>
  /** Extra class for each header cell (e.g. the table's numeric-column class). */
  className?: string
}) {
  return (
    <>
      {MEASURE_COLUMNS.map((c) => (
        <SortableTh key={c.key} label={c.label} sortKey={c.key} sort={sort} numeric className={className} title={c.title} />
      ))}
    </>
  )
}

/**
 * One row's cells for the shared measure columns, each formatted and coloured
 * by its measure's rule. A missing value shows `emptyText`, with `emptyTitle`
 * (why it is missing) as its tooltip.
 */
export function MeasureCells({
  indicators,
  className = '',
  emptyClassName = '',
  emptyText = '—',
  emptyTitle,
}: {
  /** Undefined while the instrument hasn't been measured. */
  indicators: TickerIndicators | undefined
  /** The table's numeric-cell class. */
  className?: string
  emptyClassName?: string
  emptyText?: string
  emptyTitle?: string
}) {
  return (
    <>
      {MEASURE_COLUMNS.map((c) => {
        const value = indicators ? c.value(indicators) : null
        if (value === null) {
          return (
            <td key={c.key} className={`${styles.num} ${className} ${emptyClassName}`} title={emptyTitle}>
              {emptyText}
            </td>
          )
        }
        const cls = [styles.num, className, c.strong ? styles.strong : '', TONE_CLASS[c.tone(value)]]
        return (
          <td key={c.key} className={cls.filter(Boolean).join(' ')}>
            {c.format(value)}
          </td>
        )
      })}
    </>
  )
}
