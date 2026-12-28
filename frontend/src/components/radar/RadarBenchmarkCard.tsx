import { observer } from '@legendapp/state/react'
import type { BenchmarkIndicators, Benchmark } from '../../domain/benchmark/types'
import { LastClose } from './LastClose'
import { RadarCardFrame } from './RadarCardFrame'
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

  return (
    <RadarCardFrame
      symbol={symbol}
      name={benchmarkName}
      price={<LastClose datedCloses={datedCloses} fmt={fmt} className={styles.price} />}
      headerRight={
        <button className={styles.removeBtn} onClick={() => onRemove(symbol)}>
          &times;
        </button>
      }
      error={error}
    >
      <RadarCardSections
        sma={sma}
        currentPrice={currentPrice}
        priceChanges={priceChanges}
        linearRegression={linearRegression}
        rsi={rsi}
        momentum={null}
        cleanMomentum={null}
        fmt={fmt}
      />
    </RadarCardFrame>
  )
})
