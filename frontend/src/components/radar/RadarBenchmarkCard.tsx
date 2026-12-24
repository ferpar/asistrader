import { observer } from '@legendapp/state/react'
import type { BenchmarkIndicators, Benchmark } from '../../domain/benchmark/types'
import { LastClose } from './LastClose'
import { RadarCardSections } from './RadarCardSections'
import styles from './RadarTickerCard.module.css'

interface RadarBenchmarkCardProps {
  indicators: BenchmarkIndicators
  benchmark?: Benchmark | null
  onRemove: (symbol: string) => void
}

/** Indexes are unitless quotes — display them as plain numbers, no currency. */
const benchmarkNumberFmt = new Intl.NumberFormat('en-US', {
  maximumFractionDigits: 2,
})
const fmt = (value: number) => benchmarkNumberFmt.format(value)

export const RadarBenchmarkCard = observer(function RadarBenchmarkCard({
  indicators,
  benchmark,
  onRemove,
}: RadarBenchmarkCardProps) {
  const { symbol, currentPrice, sma, priceChanges, linearRegression, rsi, datedCloses, error } =
    indicators
  const benchmarkName = benchmark?.name ?? null

  const header = (
    <div className={styles.cardHeader}>
      <div className={styles.symbolGroup}>
        <span className={styles.symbol}>{symbol}</span>
        {benchmarkName && <span className={styles.tickerName}>{benchmarkName}</span>}
        {!error && <LastClose datedCloses={datedCloses} fmt={fmt} className={styles.price} />}
      </div>
      <div className={styles.headerRight}>
        <button className={styles.removeBtn} onClick={() => onRemove(symbol)}>&times;</button>
      </div>
    </div>
  )

  if (error) {
    return (
      <div className={`${styles.card} ${styles.cardError}`}>
        {header}
        <div className={styles.errorMsg}>{error}</div>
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
        momentum={null}
        fmt={fmt}
      />
    </div>
  )
})
