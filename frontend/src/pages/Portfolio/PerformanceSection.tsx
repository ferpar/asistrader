import { useEffect, useMemo } from 'react'
import { observer } from '@legendapp/state/react'
import { useBasketOverlayStore, useBenchmarkOverlayStore } from '../../container/ContainerContext'
import { RebasedLineChart, type LevelSeries } from '../../components/charts/RebasedLineChart'
import { BenchmarkOverlayToggles } from '../../components/charts/BenchmarkOverlayToggles'
import { overlaySeries } from '../../components/charts/overlaySeries'
import { isBasketKey } from '../../components/charts/overlayColors'
import { useOverlaySelection } from '../../components/charts/useOverlaySelection'
import { fmtPct, fmtPct1 } from '../../components/portfolio/format'
import { signClass } from '../../components/portfolio/signClass'
import { getRsiTone } from '../../components/radar/rsiHelpers'
import { measureColumn } from '../../components/table/measureColumns'
import { buildPerformanceIndicators } from '../../domain/portfolio/performanceIndicators'
import { holdingMeasures } from '../../domain/portfolio/holdingMeasures'
import type { PortfolioHistory } from '../../domain/portfolio/types'
import styles from './PerformanceSection.module.css'

/** Labelled and explained as the shared Trend %/yr measure column. */
const TREND_RATE = measureColumn('trendRate')


/**
 * The Portfolio measured like an instrument: its Performance Index charted
 * against the benchmarks and Basket Indexes the user picks (all rebased to a
 * common start; Baskets dashed), and the
 * Momentum Score and radar measures computed on that index by the same
 * indicator builder the radar uses for tickers.
 */
export const PerformanceSection = observer(function PerformanceSection({
  portfolioId,
  name,
  history,
}: {
  portfolioId: number
  name: string
  history: PortfolioHistory
}) {
  const overlayStore = useBenchmarkOverlayStore()
  const benchmarks = overlayStore.benchmarks$.get()
  const benchmarkSeries = overlayStore.series$.get()
  const { selection, toggle, setByPickOrder } = useOverlaySelection()
  const basketStore = useBasketOverlayStore()
  const baskets = basketStore.baskets$.get()
  const basketSeries = basketStore.series$.get()

  const firstDate = history.rows[0]?.date ?? null
  useEffect(() => {
    if (firstDate) {
      overlayStore.load(firstDate)
      basketStore.load(firstDate)
    }
  }, [overlayStore, basketStore, firstDate])

  // Basket Indexes load lazily: only once a first Basket is picked.
  const wantsBaskets = selection.picks.some((p) => isBasketKey(p.key))
  useEffect(() => {
    if (wantsBaskets) basketStore.loadIndexes()
  }, [basketStore, wantsBaskets, firstDate])

  const indicators = useMemo(
    () => buildPerformanceIndicators(`portfolio:${portfolioId}`, history),
    [portfolioId, history],
  )
  const measures = holdingMeasures(indicators)

  const series = useMemo<LevelSeries[]>(() => {
    const index = history.rows.map((r) => ({ date: r.date, value: r.performanceIndex }))
    return overlaySeries(
      { key: `portfolio:${portfolioId}`, label: name, color: 'var(--series-1)', points: index },
      {
        benchmarks,
        benchmarkSeries,
        baskets,
        basketSeries,
        selection,
      },
    )
  }, [portfolioId, name, history, benchmarks, benchmarkSeries, baskets, basketSeries, selection])

  const measure = (label: string, title: string, value: number | null, format: (v: number) => string, tone = '') => (
    <div className={styles.measure} title={title}>
      <span className={styles.label}>{label}</span>
      {value === null ? (
        <span className={`${styles.value} ${styles.muted}`} title="Not enough Performance Index history">
          —
        </span>
      ) : (
        <span className={`${styles.value} ${tone}`}>{format(value)}</span>
      )}
    </div>
  )

  return (
    <section className={styles.section}>
      <h3>Performance</h3>
      <div className={styles.measures}>
        {measure(
          'Momentum Score',
          '0.35·1M + 0.30·3M + 0.20·6M + 0.15·1Y returns of the Performance Index',
          measures.momentum,
          fmtPct1,
          signClass(measures.momentum ?? 0),
        )}
        {measure('Bullish', 'SMA structure: bullish-ordered pairs out of 10', measures.bullishScore, (v) => `${v}/10`)}
        {measure(
          'LR 50d slope',
          '50-day linear-regression slope, % per day',
          measures.lrSlopePct,
          fmtPct,
          signClass(measures.lrSlopePct ?? 0),
        )}
        {measure('R²', 'Fit of the 50-day linear regression', measures.lrR2, (v) => v.toFixed(2))}
        {measure(TREND_RATE.label, TREND_RATE.title, measures.tir, fmtPct1, signClass(measures.tir ?? 0))}
        {measure('RSI', 'RSI (14)', measures.rsi, (v) => v.toFixed(1), getRsiTone(measures.rsi))}
      </div>
      <BenchmarkOverlayToggles
        benchmarks={benchmarks}
        baskets={baskets}
        selection={selection}
        onToggle={toggle}
        onByPickOrderChange={setByPickOrder}
      />
      <RebasedLineChart
        series={series}
        title="Performance Index"
        note="Growth of 100 from the Portfolio's returns, with Buys and Sells removed. Tracks gains, not the Portfolio's size."
        emptyText="No Performance Index yet: record a Buy to start the history."
      />
    </section>
  )
})
