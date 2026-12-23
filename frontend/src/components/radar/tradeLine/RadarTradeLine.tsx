import type {
  DatedClose,
  PriceChanges,
  SmaStructure,
  LinearRegressionResult,
  RsiIndicator,
} from '../../../domain/radar/types'
import type { TradeWithMetrics, LiveMetrics } from '../../../domain/trade/types'
import { formatPlanAge, formatOpenAge, formatPlanToOpen } from '../../../utils/trade'
import { getPositionNum } from '../../../utils/tradeLive'
import { computeTradeEta } from '../../../domain/radar/tradeEta'
import { computeConvergenceScore } from '../../../domain/radar/convergenceScore'
import { EtaCell } from './EtaCell'
import { TradeActions } from '../../TradeActions'
import { ConvergenceChip } from '../../ConvergenceChip'
import { QuoteAsOf, QuoteValue } from '../../QuoteTime'
import styles from '../RadarTickerCard.module.css'

const formatPercentShort = (value: number) =>
  new Intl.NumberFormat('en-US', { style: 'percent', minimumFractionDigits: 1, maximumFractionDigits: 1 }).format(value)

function statusClass(status: TradeWithMetrics['status']): string {
  switch (status) {
    case 'plan': return styles.statusPlan
    case 'ordered': return styles.statusOrdered
    case 'open': return styles.statusOpen
    case 'close': return styles.statusClose
    case 'canceled': return styles.statusCanceled
    default: return ''
  }
}

export interface RadarTradeLineProps {
  trade: TradeWithMetrics
  metric: LiveMetrics | undefined
  priceChanges: PriceChanges
  datedCloses: DatedClose[]
  fmt: (value: number) => string
  leading?: React.ReactNode
  /** Indicator inputs for the convergence-score chip. Omit to hide the chip. */
  sma?: SmaStructure
  lr20?: LinearRegressionResult
  rsi?: RsiIndicator
}

export function RadarTradeLine({
  trade,
  metric,
  priceChanges,
  datedCloses,
  fmt,
  leading,
  sma,
  lr20,
  rsi,
}: RadarTradeLineProps) {
  const eta = computeTradeEta(trade, metric, priceChanges, datedCloses)
  const positionNum = getPositionNum(metric)
  const peDistNum = metric?.distanceToPE?.toNumber() ?? null
  const pnlNum = metric?.unrealizedPnL?.toNumber() ?? null
  const pnlPctNum = metric?.unrealizedPnLPct?.toNumber() ?? null

  const showPeDist = trade.status === 'plan' || trade.status === 'ordered'
  const showPnl = trade.status === 'open'
  const showPosition = trade.status === 'open'
  // The convergence score is anchored to PE drift, so it only reads cleanly
  // for trades that haven't opened yet.
  const showConvergence = trade.status === 'plan' || trade.status === 'ordered'
  const convergence = showConvergence
    ? computeConvergenceScore({
        positionPct: peDistNum,
        peEta: eta.pe,
        priceChanges,
        sma: sma ?? null,
        lr20: lr20 ?? null,
        rsi: rsi ?? null,
      })
    : null

  const pnlText = showPnl && pnlNum !== null && pnlPctNum !== null
    ? `${fmt(pnlNum)} (${formatPercentShort(pnlPctNum)})`
    : '-'

  const currentPriceNum = metric?.currentPrice?.toNumber() ?? null
  const quoteAsOf = metric?.quoteAsOf ?? null
  const now = new Date()

  return (
    <div className={styles.tradeRow}>
      {leading}
      <span className={styles.tradeId}>#{trade.number ?? trade.id}</span>
      <span className={`${styles.tradeStatus} ${statusClass(trade.status)}`}>{trade.status}</span>
      <span className={styles.tradeCell}>
        <span className={styles.tradeCellLabel}>Plan Age</span>
        <span>{formatPlanAge(trade)}</span>
      </span>
      <span className={styles.tradeCell}>
        <span className={styles.tradeCellLabel}>Open Age</span>
        <span>{formatOpenAge(trade)}</span>
      </span>
      <span className={styles.tradeCell}>
        <span className={styles.tradeCellLabel}>Plan→Open</span>
        <span>{formatPlanToOpen(trade)}</span>
      </span>
      <span className={styles.tradeCell}>
        <span className={styles.tradeCellLabel}>Position</span>
        <span
          className={
            showPosition && positionNum !== null
              ? (positionNum >= 0 ? styles.distanceNear : styles.distanceDanger)
              : ''
          }
        >
          <QuoteValue asOf={quoteAsOf} now={now}>
            {showPosition && positionNum !== null ? formatPercentShort(positionNum) : '-'}
          </QuoteValue>
        </span>
      </span>
      <span className={styles.tradeCell}>
        <span className={styles.tradeCellLabel}>PE Dist</span>
        <span
          className={
            showPeDist && peDistNum !== null
              ? (peDistNum > 0 ? styles.distanceNear : peDistNum < 0 ? styles.distanceDanger : '')
              : ''
          }
        >
          <QuoteValue asOf={quoteAsOf} now={now}>
            {showPeDist && peDistNum !== null ? formatPercentShort(peDistNum) : '-'}
          </QuoteValue>
        </span>
      </span>
      <span className={styles.tradeCell}>
        <span className={styles.tradeCellLabel}>PnL</span>
        <span className={showPnl && pnlNum !== null ? (pnlNum > 0 ? 'positive' : 'negative') : ''}>
          <QuoteValue asOf={quoteAsOf} now={now}>{pnlText}</QuoteValue>
        </span>
      </span>
      {quoteAsOf && (
        <span className={styles.tradeCell}>
          <span className={styles.tradeCellLabel}>Quote</span>
          <QuoteAsOf asOf={quoteAsOf} now={now} />
        </span>
      )}
      <EtaCell label="ETA→PE" kind="pe" cell={eta.pe} />
      <EtaCell label="ETA→TP" kind="tp" cell={eta.tp} />
      <EtaCell label="ETA→SL" kind="sl" cell={eta.sl} />
      {convergence && (
        <span className={styles.tradeCell}>
          <span className={styles.tradeCellLabel}>Conv.</span>
          <ConvergenceChip score={convergence} />
        </span>
      )}
      <span className={styles.tradeActionsCell}>
        <TradeActions trade={trade} currentPrice={currentPriceNum} />
      </span>
    </div>
  )
}
