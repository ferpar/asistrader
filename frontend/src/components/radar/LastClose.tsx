import type { DatedClose } from '../../domain/radar/types'
import { formatLastCloseLabel, lastClose } from '../../domain/radar/lastClose'
import { isCloseStale } from '../../domain/shared/staleClose'
import { parseDateOnly } from '../../utils/dateOnly'
import styles from './LastClose.module.css'

interface LastCloseProps {
  datedCloses: readonly DatedClose[]
  fmt: (value: number) => string
  /** The host's price styling (size, placement). */
  className?: string
}

/** An instrument's headline price on Radar: the Last Close, labelled with its
 *  date, which is highlighted when it's stale (`isCloseStale`). */
export function LastClose({ datedCloses, fmt, className }: LastCloseProps) {
  const last = lastClose(datedCloses)
  if (!last) return null
  const stale = isCloseStale(parseDateOnly(last.date), new Date())
  return <LastCloseValue close={last.close} date={last.date} fmt={fmt} className={className} stale={stale} />
}

interface LastCloseValueProps {
  close: number
  /** The session's date, YYYY-MM-DD. */
  date: string
  fmt: (value: number) => string
  className?: string
  /** The tooltip; by default, what a Last Close is. */
  title?: string
  /** Out of date: only for prices of today, not a Simulation's. */
  stale?: boolean
}

/** A Last Close shown the same way everywhere: "$236.73 close 22 Dec". */
export function LastCloseValue({
  close,
  date,
  fmt,
  className,
  stale = false,
  title = stale
    ? 'Stale Last Close: no newer close has been stored for at least three weekdays'
    : 'Last Close: the close of the latest finished session',
}: LastCloseValueProps) {
  return (
    <span className={className} title={title}>
      {fmt(close)} <span className={`${styles.date} ${stale ? styles.stale : ''}`} data-stale={stale || undefined}>{formatLastCloseLabel(date)}</span>
    </span>
  )
}
