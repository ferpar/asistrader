import { formatDayMonth } from '../utils/dateOnly'
import type { StaleCloses } from '../domain/shared/staleClose'
import styles from './StaleClosesNotice.module.css'

/** Warns that figures measured at the Last Close are out of date. `subject`
 *  names what was counted ("Holdings", "instruments"). */
export function StaleClosesNotice({
  closes,
  subject,
  now = new Date(),
}: {
  closes: StaleCloses | null
  subject: string
  now?: Date
}) {
  if (!closes) return null
  const { stale, total, newest } = closes
  return (
    <p className={styles.notice} role="status">
      <strong>Prices are out of date.</strong> {stale === total ? `All ${total}` : `${stale} of ${total}`}{' '}
      {subject} have no close newer than {formatDayMonth(newest, now)}, so prices and gains here miss any
      move since. The nightly price update may be failing.
    </p>
  )
}
