import { observer } from '@legendapp/state/react'
import type { TickerIndicators } from '../../domain/radar/types'
import type { Ticker } from '../../domain/ticker/types'
import type { TradeWithMetrics, LiveMetrics } from '../../domain/trade/types'
import { formatPrice } from '../../utils/priceFormat'
import { RadarTradeLine } from './tradeLine/RadarTradeLine'
import { LastClose } from './LastClose'
import { RadarCardSections } from './RadarCardSections'
import styles from './RadarTickerCard.module.css'

interface RadarTickerCardProps {
  indicators: TickerIndicators
  ticker?: Ticker | null
  trades: TradeWithMetrics[]
  liveMetrics: Record<number, LiveMetrics>
  isFavorite: boolean
  onToggleFavorite: (symbol: string) => void
  onNewTrade: (symbol: string) => void
}

function countByStatus(trades: TradeWithMetrics[]) {
  let plan = 0, ordered = 0, open = 0, closed = 0
  for (const t of trades) {
    if (t.status === 'plan') plan++
    else if (t.status === 'ordered') ordered++
    else if (t.status === 'open') open++
    else if (t.status === 'close') closed++
  }
  return { plan, ordered, open, closed }
}

export const RadarTickerCard = observer(function RadarTickerCard({
  indicators,
  ticker,
  trades,
  liveMetrics,
  isFavorite,
  onToggleFavorite,
  onNewTrade,
}: RadarTickerCardProps) {
  const { symbol, currentPrice, sma, priceChanges, linearRegression, rsi, momentum, datedCloses, error } = indicators
  // The headline price and the SMA position are measured at the Last Close,
  // like every indicator below (ADR 0010).
  const fmt = (value: number) => formatPrice(value, ticker?.currency, ticker?.priceHint)
  const tickerName = ticker?.name ?? null
  const counts = countByStatus(trades)
  const activeTrades = trades.filter((t) => t.status === 'plan' || t.status === 'ordered' || t.status === 'open')

  const header = (
    <div className={styles.cardHeader}>
      <div className={styles.symbolGroup}>
        <span className={styles.symbol}>{symbol}</span>
        {tickerName && <span className={styles.tickerName}>{tickerName}</span>}
        {!error && <LastClose datedCloses={datedCloses} fmt={fmt} className={styles.price} />}
      </div>
      <div className={styles.headerRight}>
        <div className={styles.tradeCounts} title="plan / ordered / open / closed">
          <span className={`${styles.countChip} ${styles.countPlan}`}>
            <span className={styles.countLabel}>P</span>
            <span className={styles.countValue}>{counts.plan}</span>
          </span>
          <span className={`${styles.countChip} ${styles.countOrdered}`}>
            <span className={styles.countLabel}>Or</span>
            <span className={styles.countValue}>{counts.ordered}</span>
          </span>
          <span className={`${styles.countChip} ${styles.countOpen}`}>
            <span className={styles.countLabel}>Op</span>
            <span className={styles.countValue}>{counts.open}</span>
          </span>
          <span className={`${styles.countChip} ${styles.countClosed}`}>
            <span className={styles.countLabel}>C</span>
            <span className={styles.countValue}>{counts.closed}</span>
          </span>
        </div>
        <button
          className={`${styles.favoriteBtn} ${isFavorite ? styles.favoriteActive : ''}`}
          onClick={() => onToggleFavorite(symbol)}
          title={isFavorite ? 'Remove from favorites' : 'Add to favorites'}
          aria-pressed={isFavorite}
          aria-label={isFavorite ? `Unfavorite ${symbol}` : `Favorite ${symbol}`}
        >
          {isFavorite ? '★' : '☆'}
        </button>
      </div>
    </div>
  )

  const footer = (
    <div className={styles.cardFooter}>
      <button
        className={`${styles.btnAction} ${styles.btnNewTrade}`}
        onClick={() => onNewTrade(symbol)}
      >
        + New Trade
      </button>
    </div>
  )

  if (error) {
    return (
      <div className={`${styles.card} ${styles.cardError}`}>
        {header}
        <div className={styles.errorMsg}>{error}</div>
        {footer}
      </div>
    )
  }

  return (
    <div className={styles.card}>
      {header}

      <RadarCardSections
        sma={sma}
        currentPrice={currentPrice}
        priceChanges={priceChanges}
        linearRegression={linearRegression}
        rsi={rsi}
        momentum={momentum}
        fmt={fmt}
      />

      {activeTrades.length > 0 && (
        <div className={styles.tradesSection}>
          <div className={styles.sectionLabel}>Active Trades</div>
          <div className={styles.tradesList}>
            {activeTrades.map((t) => (
              <RadarTradeLine
                key={t.id}
                trade={t}
                metric={liveMetrics[t.id]}
                priceChanges={priceChanges}
                datedCloses={datedCloses}
                fmt={fmt}
                sma={sma}
                lr20={linearRegression.lr20}
                rsi={rsi}
              />
            ))}
          </div>
        </div>
      )}

      {footer}
    </div>
  )
})
