import type { CleanMomentum } from '../../domain/radar/types'
import styles from './RadarTickerCard.module.css'

interface CleanMomentumSectionProps {
  cleanMomentum: CleanMomentum
}

const formatPercent = (value: number) =>
  new Intl.NumberFormat('en-US', { style: 'percent', minimumFractionDigits: 1, maximumFractionDigits: 1 }).format(value)

const tone = (value: number | null) => (value === null ? '' : value >= 0 ? 'positive' : 'negative')

const FITS = [
  ['1M', 'fit1m'],
  ['3M', 'fit3m'],
  ['6M', 'fit6m'],
  ['1Y', 'fit1y'],
] as const

/**
 * Clean Momentum block, under the Momentum Score's: the score, and how closely
 * each window's closes follow its trend line (R², 0 to 1), with the trend
 * itself in the tooltip. Windows and weights are the Momentum Score's. The
 * score shows "-" until a full year of adjusted closes is available.
 */
export function CleanMomentumSection({ cleanMomentum }: CleanMomentumSectionProps) {
  return (
    <div className={styles.section} data-testid="clean-momentum">
      <div className={styles.sectionLabel}>Clean Momentum · R²</div>
      <div className={styles.rsiRow}>
        <span
          className={`${styles.rsiValue} ${tone(cleanMomentum.score)}`}
          title={
            cleanMomentum.score === null
              ? 'Needs a year of adjusted closes'
              : "The Momentum Score's weights on each window's trend × its R² (adjusted closes): steady climbs score above sudden jumps. A ranking score, not a return"
          }
        >
          {cleanMomentum.score !== null ? formatPercent(cleanMomentum.score) : '-'}
        </span>
        <div className={styles.changeGrid}>
          {FITS.map(([label, key]) => {
            const { trend, r2 } = cleanMomentum[key]
            return (
              <div
                key={key}
                className={styles.changeItem}
                title={trend !== null ? `${label} trend ${formatPercent(trend)}` : undefined}
              >
                <span className={styles.changeLabel}>{label}</span>
                <span>{r2 !== null ? r2.toFixed(2) : '-'}</span>
              </div>
            )
          })}
        </div>
      </div>
    </div>
  )
}
