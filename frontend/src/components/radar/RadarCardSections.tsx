import type {
  CleanMomentum,
  LinearRegressionStructure,
  MomentumScore,
  PriceChanges,
  RsiIndicator,
  SmaStructure,
} from '../../domain/radar/types'
import { SmaStructureSection } from './SmaStructureSection'
import { LinearRegressionSection } from './LinearRegressionSection'
import { MomentumSection } from './MomentumSection'
import { CleanMomentumSection } from './CleanMomentumSection'
import { RsiSparkline } from './RsiSparkline'
import { divergenceRange, divergenceTitle, getRsiTone } from './rsiHelpers'
import styles from './RadarTickerCard.module.css'

interface RadarCardSectionsProps {
  sma: SmaStructure
  /** The Last Close, which the SMA strip is placed against. */
  currentPrice: number | null
  priceChanges: PriceChanges
  linearRegression: LinearRegressionStructure
  rsi: RsiIndicator
  /** Null on a card without one (a Benchmark's). */
  momentum: MomentumScore | null
  /** Null on a card without one (a Benchmark's). */
  cleanMomentum: CleanMomentum | null
  /** Formats an absolute price-space value. */
  fmt: (value: number) => string
}

const formatPercent = (value: number) =>
  new Intl.NumberFormat('en-US', { style: 'percent', minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(value)

const tone = (value: number | null) => (value !== null && value >= 0 ? 'positive' : 'negative')

/**
 * The indicator sections every Radar card shows, in order: SMA structure,
 * average daily change, Momentum Score and Clean Momentum (when the card has
 * them), the linear regressions and RSI with its divergences. Shared by the live Radar's
 * ticker and Benchmark cards and a Simulation's cards, so they stay alike.
 */
export function RadarCardSections({
  sma,
  currentPrice,
  priceChanges,
  linearRegression,
  rsi,
  momentum,
  cleanMomentum,
  fmt,
}: RadarCardSectionsProps) {
  return (
    <div className={styles.sections}>
      <SmaStructureSection sma={sma} price={currentPrice} fmt={fmt} />

      <div className={styles.section}>
        <div className={styles.sectionLabel}>Avg Daily Change</div>
        <div className={styles.changeGrid}>
          <div className={styles.changeItem}>
            <span className={styles.changeLabel}>50d</span>
            <span className={tone(priceChanges.avgChange50d)}>
              {priceChanges.avgChange50d !== null ? fmt(priceChanges.avgChange50d) : '-'}
            </span>
            <span className={tone(priceChanges.avgChangePct50d)}>
              {priceChanges.avgChangePct50d !== null ? formatPercent(priceChanges.avgChangePct50d) : '-'}
            </span>
          </div>
          <div className={styles.changeItem}>
            <span className={styles.changeLabel}>5d</span>
            <span className={tone(priceChanges.avgChange5d)}>
              {priceChanges.avgChange5d !== null ? fmt(priceChanges.avgChange5d) : '-'}
            </span>
            <span className={tone(priceChanges.avgChangePct5d)}>
              {priceChanges.avgChangePct5d !== null ? formatPercent(priceChanges.avgChangePct5d) : '-'}
            </span>
          </div>
        </div>
      </div>

      {momentum && <MomentumSection momentum={momentum} />}
      {cleanMomentum && <CleanMomentumSection cleanMomentum={cleanMomentum} />}

      <LinearRegressionSection linearRegression={linearRegression} fmt={fmt} />

      <div className={styles.section}>
        <div className={styles.sectionLabel}>RSI (14)</div>
        <div className={styles.rsiRow}>
          <span className={`${styles.rsiValue} ${getRsiTone(rsi.latest)}`}>
            {rsi.latest !== null ? rsi.latest.toFixed(1) : '-'}
          </span>
          {rsi.divergence.bearish && (
            <span className={`${styles.divBadge} ${styles.divBearish}`} title={divergenceTitle(rsi.divergence.bearish)}>
              ▼ Bearish · {rsi.divergence.bearish.strength}
            </span>
          )}
          {rsi.divergence.bullish && (
            <span className={`${styles.divBadge} ${styles.divBullish}`} title={divergenceTitle(rsi.divergence.bullish)}>
              ▲ Bullish · {rsi.divergence.bullish.strength}
            </span>
          )}
        </div>
        {(rsi.divergence.bearish || rsi.divergence.bullish) && (
          <div className={styles.divDates}>
            {rsi.divergence.bearish && (
              <span title={divergenceTitle(rsi.divergence.bearish)}>▼ {divergenceRange(rsi.divergence.bearish)}</span>
            )}
            {rsi.divergence.bullish && (
              <span title={divergenceTitle(rsi.divergence.bullish)}>▲ {divergenceRange(rsi.divergence.bullish)}</span>
            )}
          </div>
        )}
        <RsiSparkline rsi={rsi} />
      </div>
    </div>
  )
}
