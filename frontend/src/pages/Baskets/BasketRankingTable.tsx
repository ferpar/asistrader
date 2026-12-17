import { useCallback, type ReactNode } from 'react'
import type { BasketKind, RankingRow } from '../../domain/basket/types'
import { useMultiSort, useSortedRows } from '../../hooks/useMultiSort'
import { SortableTh } from '../../components/table/SortableTh'
import { ShowMore } from '../../components/table/ShowMore'
import { MeasureCells, MeasureHeaders } from '../../components/table/MeasureCells'
import { isMeasureKey, measureValue, type MeasureKey } from '../../components/table/measureColumns'
import { useTopN } from '../../hooks/useTopN'
import styles from './Baskets.module.css'

type RankingKey = 'name' | 'kind' | 'members' | MeasureKey

const KIND_LABEL: Record<RankingRow['kind'], string> = {
  curated: 'Curated',
  personal: 'Personal',
  benchmark: 'Benchmark',
}

function value(row: RankingRow, key: RankingKey): string | number | null {
  if (isMeasureKey(key)) return measureValue(row.indicators, key)
  switch (key) {
    case 'name':
      return row.name
    case 'kind':
      return KIND_LABEL[row.kind]
    case 'members':
      return row.memberCount
  }
}

type BasketRow = Extract<RankingRow, { kind: BasketKind }>

/** Rows shown before "Show all", as on the Trades table. */
export const RANKING_ROW_LIMIT = 25

interface BasketRankingTableProps {
  rows: RankingRow[]
  onOpen: (id: number) => void
  /** Per-Basket actions (copy, rename…) in a trailing column; benchmarks get none. */
  renderActions?: (row: BasketRow) => ReactNode
}

/**
 * Baskets and benchmark reference rows measured on their index series, sorted
 * by Momentum Score by default. Every column sorts; shift-click adds a
 * tie-breaker. The Kind column marks Curated, Personal and benchmark rows.
 */
export function BasketRankingTable({ rows, onOpen, renderActions }: BasketRankingTableProps) {
  const sort = useMultiSort<RankingKey>([{ key: 'momentum', dir: 'desc' }])
  const getValue = useCallback(value, [])
  const sorted = useSortedRows(rows, sort.terms, getValue)
  const top = useTopN(sorted, RANKING_ROW_LIMIT)

  const th = (label: string, key: RankingKey, title?: string, numeric = true) => (
    <SortableTh label={label} sortKey={key} numeric={numeric} sort={sort} title={title} />
  )

  return (
    <div className={styles.tableWrap}>
      <table className={styles.table}>
        <thead>
          <tr>
            {th('Basket', 'name', undefined, false)}
            {th('Kind', 'kind', undefined, false)}
            {th('Members', 'members')}
            <MeasureHeaders sort={sort} />
            {renderActions && <th aria-label="Actions" />}
          </tr>
        </thead>
        <tbody>
          {top.visible.map((row) => {
            const isBasket = row.kind !== 'benchmark'
            return (
              <tr key={`${row.kind}:${row.id}`}>
                <td className={isBasket ? undefined : styles.referenceName}>
                  {isBasket ? (
                    <button type="button" className={styles.linkButton} onClick={() => onOpen(row.id)}>
                      {row.name}
                    </button>
                  ) : (
                    row.name
                  )}
                </td>
                <td>
                  <span className={`${styles.badge} ${styles[row.kind]}`}>{KIND_LABEL[row.kind]}</span>
                </td>
                <td className={styles.num}>{row.memberCount ?? '—'}</td>
                <MeasureCells indicators={row.indicators} />
                {renderActions && (
                  <td className={styles.rowActions}>{row.kind !== 'benchmark' && renderActions(row)}</td>
                )}
              </tr>
            )
          })}
        </tbody>
      </table>
      {top.canExpand && <ShowMore expanded={top.expanded} total={top.total} onToggle={top.toggle} />}
    </div>
  )
}
