import { formatDayMonth } from '../utils/dateOnly'
import { isMostlyStale, type StaleCloses } from '../domain/shared/staleClose'
import styles from './StaleClosesNotice.module.css'

/**
 * Warns that figures measured at the Last Close are out of date. When most
 * are, the price update is the likely cause; when only a few are, it names
 * them, since those instruments have probably stopped trading. `subject` names
 * what was counted ("Holdings", "instruments").
 */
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
  const { stale, total } = closes
  const have = stale.length === 1 ? 'has' : 'have'
  if (!isMostlyStale(closes)) {
    return (
      <p className={styles.notice} role="status">
        <strong>
          {stale.length} of {total} {subject} {have} an out-of-date price:
        </strong>{' '}
        {stale.map((c) => `${c.symbol} (last price ${formatDayMonth(c.date, now)})`).join(', ')}. Figures here
        miss any move since. Trading may have stopped.
      </p>
    )
  }
  return (
    <p className={styles.notice} role="status">
      <strong>Prices are out of date.</strong>{' '}
      {stale.length === total && total > 1 ? `All ${total}` : `${stale.length} of ${total}`} {subject} {have} no close
      newer than {formatDayMonth(stale[0].date, now)}, so prices and gains here miss any move since. The nightly price update
      may be failing.
    </p>
  )
}
