import { formatTargetPace, type TargetPace, type TargetPaceState } from '../../domain/targetPace/targetPace'
import { targetPaceTooltip } from './targetPaceColumn'
import styles from './TargetPaceCell.module.css'

const STATE_CLASS: Record<TargetPaceState, string> = {
  ahead: styles.ahead,
  'on-pace': styles.onPace,
  behind: styles.behind,
  receding: styles.receding,
  reached: styles.reached,
}

/**
 * One row's Target Pace: "ahead 20–60d", "on pace", "behind 10–40d",
 * "receding" or "reached", coloured by state, with the target, the price
 * and each speed's estimate on hover. Without one, a dash (an ellipsis
 * while `loading`) saying why in `emptyTitle`.
 */
export function TargetPaceCell({
  pace,
  loading = false,
  emptyTitle,
  className = '',
  emptyClassName = '',
}: {
  pace: TargetPace | null
  /** Whether the closes it needs may still be on their way. */
  loading?: boolean
  emptyTitle: string
  className?: string
  emptyClassName?: string
}) {
  if (!pace) {
    return (
      <td className={`${styles.cell} ${className} ${emptyClassName}`} title={emptyTitle}>
        {loading ? '…' : '—'}
      </td>
    )
  }
  return (
    <td className={`${styles.cell} ${className} ${STATE_CLASS[pace.state]}`} title={targetPaceTooltip(pace)}>
      {formatTargetPace(pace)}
    </td>
  )
}
