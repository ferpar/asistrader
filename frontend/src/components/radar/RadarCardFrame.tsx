import type { ReactNode } from 'react'
import styles from './RadarTickerCard.module.css'

interface RadarCardFrameProps {
  symbol: string
  name: string | null
  /** The headline price (the Last Close), shown unless the card errored. */
  price: ReactNode
  /** The header's right side (trade counts, favourite, remove). */
  headerRight?: ReactNode
  /** Why the card couldn't be computed: shown instead of its sections. */
  error: string | null
  /** Drawn last, errored or not. */
  footer?: ReactNode
  /** The card's sections. */
  children: ReactNode
  testId?: string
}

/**
 * The frame every Radar card shares, the live Radar's and a Simulation's:
 * a header with the symbol, name and Last Close, then the sections (or the
 * error), then the footer.
 */
export function RadarCardFrame({ symbol, name, price, headerRight, error, footer, children, testId }: RadarCardFrameProps) {
  return (
    <div className={error ? `${styles.card} ${styles.cardError}` : styles.card} data-testid={testId}>
      <div className={styles.cardHeader}>
        <div className={styles.symbolGroup}>
          <span className={styles.symbol}>{symbol}</span>
          {name && <span className={styles.tickerName}>{name}</span>}
          {!error && price}
        </div>
        {headerRight && <div className={styles.headerRight}>{headerRight}</div>}
      </div>
      {error ? <div className={styles.errorMsg}>{error}</div> : children}
      {footer}
    </div>
  )
}
