import { useLayoutEffect, useRef, useState, type CSSProperties } from 'react'
import type { Vigor } from '../../domain/vigor/types'
import { SortableTh, type SortCtl } from './SortableTh'
import { VIGOR_KEY, VIGOR_LABEL, VIGOR_METRICS, VIGOR_TITLE, vigorHue } from './vigorColumn'
import styles from './VigorCell.module.css'

const VIEWPORT_PAD = 8
const GAP = 6

/** The Vigor column's sortable header. */
export function VigorHeader<K extends string>({
  sort,
  className,
}: {
  sort: SortCtl<K | typeof VIGOR_KEY>
  className?: string
}) {
  return (
    <SortableTh label={VIGOR_LABEL} sortKey={VIGOR_KEY} sort={sort} numeric className={className} title={VIGOR_TITLE} />
  )
}

/** Why a row has no Vigor to show. */
function emptyTitle(vigor: Vigor | undefined, loading: boolean): string {
  if (vigor) return 'Not enough price history'
  return loading ? 'Scoring…' : 'Not scored yet: no market data loaded for this ticker'
}

/**
 * One row's Vigor cell: the score as a red→green chip with the per-metric
 * breakdown on hover or focus. Without a score, a dash (an ellipsis while
 * `loading`) saying why in its tooltip.
 */
export function VigorCell({
  vigor,
  loading = false,
  className = '',
  emptyClassName = '',
}: {
  /** Undefined while the row hasn't been scored. */
  vigor: Vigor | undefined
  /** Whether a score may still be on its way. */
  loading?: boolean
  className?: string
  emptyClassName?: string
}) {
  if (!vigor || vigor.score === null) {
    return (
      <td className={`${styles.num} ${className} ${emptyClassName}`} title={emptyTitle(vigor, loading)}>
        {!vigor && loading ? '…' : '—'}
      </td>
    )
  }
  return (
    <td className={`${styles.num} ${className}`}>
      <VigorChip vigor={vigor} score={vigor.score} />
    </td>
  )
}

/** A Vigor score as a red→green chip, with its breakdown on hover or focus. */
export function VigorChip({ vigor, score }: { vigor: Vigor; score: number }) {
  const chipRef = useRef<HTMLSpanElement>(null)
  const popRef = useRef<HTMLSpanElement>(null)
  const [pos, setPos] = useState<{ left: number; top: number } | null>(null)

  // The popover is fixed-positioned so the table's scrolling box doesn't
  // clip it: right-aligned under the chip (above it when there's no room
  // below), clamped into the viewport once it can be measured. The place
  // depends only on the chip and the popover, so re-running settles.
  const open = () => {
    const rect = chipRef.current?.getBoundingClientRect()
    if (rect) setPos({ left: rect.left, top: rect.bottom + GAP })
  }
  useLayoutEffect(() => {
    if (!pos || !popRef.current || !chipRef.current) return
    const pop = popRef.current.getBoundingClientRect()
    const chip = chipRef.current.getBoundingClientRect()
    const maxLeft = window.innerWidth - pop.width - VIEWPORT_PAD
    const left = Math.max(VIEWPORT_PAD, Math.min(chip.right - pop.width, maxLeft))
    const below = chip.bottom + GAP
    const top =
      below + pop.height > window.innerHeight - VIEWPORT_PAD
        ? Math.max(VIEWPORT_PAD, chip.top - pop.height - GAP)
        : below
    if (left !== pos.left || top !== pos.top) setPos({ left, top })
  }, [pos])

  const rounded = Math.round(score)
  return (
    <span
      ref={chipRef}
      className={styles.chip}
      style={{ '--vigor-hue': vigorHue(score) } as CSSProperties}
      tabIndex={0}
      aria-label={`Vigor ${rounded} of 100`}
      onMouseEnter={open}
      onMouseLeave={() => setPos(null)}
      onFocus={open}
      onBlur={() => setPos(null)}
    >
      {rounded}
      {pos && (
        <span ref={popRef} className={styles.popover} style={{ left: pos.left, top: pos.top }} role="tooltip">
          <span className={styles.popoverTitle}>
            Vigor {rounded}
            {vigor.asOf && <span className={styles.muted}> · {vigor.asOf}</span>}
          </span>
          <table className={styles.breakdown}>
            <thead>
              <tr>
                <th>Metric</th>
                <th>Value</th>
                <th className={styles.numCol} title="The value on the metric's fixed 0–100 scale">
                  Scale
                </th>
                <th className={styles.numCol}>Weight</th>
                <th className={styles.numCol}>Points</th>
              </tr>
            </thead>
            <tbody>
              {vigor.metrics.map((m) => {
                const meta = VIGOR_METRICS[m.key]
                const missing = m.contribution === null
                return (
                  <tr key={m.key} className={missing ? styles.muted : undefined}>
                    <td title={meta.title}>{meta.label}</td>
                    <td>{m.value === null ? 'n/a' : meta.format(m.value)}</td>
                    <td className={styles.numCol}>{m.normalized === null ? '—' : (m.normalized * 100).toFixed(0)}</td>
                    <td className={styles.numCol}>{Math.round(m.weight * 100)}%</td>
                    <td className={styles.numCol}>{m.contribution === null ? '—' : m.contribution.toFixed(1)}</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
          <span className={styles.muted}>
            Points add up to the Vigor: each metric's scale times its weight. A metric without enough history
            drops out and the others' weights grow to fill in.
          </span>
        </span>
      )}
    </span>
  )
}
