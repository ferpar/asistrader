import type { DatedClose } from '../../domain/radar/types'
import { formatLastCloseLabel, lastCloseDate } from '../../domain/radar/lastClose'
import styles from './RadarTickerCard.module.css'

interface LastCloseProps {
  /** The Last Close itself (the indicators' `currentPrice`). */
  close: number
  datedCloses: readonly DatedClose[]
  fmt: (value: number) => string
}

/** A Radar card's headline price: the Last Close, labelled with its date. */
export function LastClose({ close, datedCloses, fmt }: LastCloseProps) {
  const date = lastCloseDate(datedCloses)
  return (
    <span className={styles.price} title="Last Close: the close of the latest finished session">
      {fmt(close)}
      {date && <span className={styles.priceDate}> {formatLastCloseLabel(date)}</span>}
    </span>
  )
}
