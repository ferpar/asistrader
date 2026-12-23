import type { DatedClose } from '../../domain/radar/types'
import { formatLastCloseLabel, lastClose } from '../../domain/radar/lastClose'
import styles from './LastClose.module.css'

interface LastCloseProps {
  datedCloses: readonly DatedClose[]
  fmt: (value: number) => string
  /** The host's price styling (size, placement). */
  className?: string
}

/** An instrument's headline price on Radar: the Last Close, labelled with its date. */
export function LastClose({ datedCloses, fmt, className }: LastCloseProps) {
  const last = lastClose(datedCloses)
  if (!last) return null
  return (
    <span className={className} title="Last Close: the close of the latest finished session">
      {fmt(last.close)} <span className={styles.date}>{formatLastCloseLabel(last.date)}</span>
    </span>
  )
}
