import { useCallback, useEffect, useMemo } from 'react'
import { observer } from '@legendapp/state/react'
import { useRouterStore, useSimulationStore } from '../../container/ContainerContext'
import { signClass } from '../../components/portfolio/signClass'
import { disclosure } from '../../domain/simulation/disclosure'
import { isPlayable } from '../../domain/simulation/play'
import type { SimulationReview } from '../../domain/simulation/SimulationStore'
import { MODE_LABELS, STATUS_LABELS, playerLabel, sessionLabel } from '../../domain/simulation/types'
import { RevealSection } from './RevealSection'
import { SimulationPlayPage } from './SimulationPlayPage'
import { HoldingsTable, PendingOrdersTable, PerformanceSection, TransactionsSection } from './SimulationSections'
import { fmtReturn, horizonLabel, money } from './format'
import styles from './Simulations.module.css'

function Banner({ review }: { review: SimulationReview }) {
  const { simulation, reveal } = review
  if (simulation.status === 'active') {
    return (
      <p className={styles.banner}>
        Running: shown exactly as {simulation.player.name === null ? 'you see' : `${simulation.player.name} sees`} it.
        {simulation.mode === 'blind' &&
          ' Instruments go by aliases, prices are rebased to 100 and days are sessions since the start, so no date is spoiled.'}
      </p>
    )
  }
  if (simulation.status === 'revealing' || reveal?.status === 'pending') {
    return <p className={styles.banner}>Its Horizon is reached: the Reveal is being computed.</p>
  }
  if (reveal?.status === 'failed') {
    return (
      <p className={`${styles.banner} ${styles.bannerFailed}`}>
        The Reveal couldn't be computed, so it isn't counted in the Training Record: {reveal.failure}
      </p>
    )
  }
  return null
}

/**
 * One Simulation under review: its Simulated Portfolio's Holdings, pending
 * orders, Transactions with their Rationales and Performance Index, exactly
 * as its Player saw them; once revealed, the Reveal against the baselines
 * and what the aliases and sessions stood for. Read only through the
 * Simulation endpoints. A running Simulation of the user's own opens to be
 * played instead (`SimulationPlayPage`); an agent's is only reviewed.
 */
export const SimulationDetailPage = observer(function SimulationDetailPage({ simulationId }: { simulationId: number }) {
  const store = useSimulationStore()
  const router = useRouterStore()

  useEffect(() => {
    store.loadReview(simulationId)
    // A `revealing` one is read again until its Reveal is stored (`SimulationStore`).
    return () => store.stopReviewPolling()
  }, [store, simulationId])

  const review = store.review$.get()
  const loading = store.reviewLoading$.get()
  const error = store.reviewError$.get()
  const reveal = review?.reveal ?? null
  const disclosed = useMemo(() => disclosure(reveal), [reveal])
  // Played to its Horizon: its review takes over, `revealing` until the Reveal is stored.
  const reload = useCallback(() => store.loadReview(simulationId), [store, simulationId])

  const back = (
    <button type="button" className={styles.link} onClick={() => router.navigate('/portfolio/simulations')}>
      ← Simulations
    </button>
  )
  if (error) {
    return (
      <section>
        {back}
        <p className={styles.error}>{error}</p>
      </section>
    )
  }
  if (!review || review.simulation.id !== simulationId) {
    return (
      <section>
        {back}
        <p className={styles.empty}>{loading ? 'Loading…' : 'Simulation not found'}</p>
      </section>
    )
  }

  if (isPlayable(review.simulation)) {
    return <SimulationPlayPage simulationId={simulationId} onFinished={reload} back={back} />
  }

  const { simulation, portfolio, transactions, performance } = review
  const currency = simulation.currency
  const blind = simulation.mode === 'blind'

  return (
    <section>
      {back}
      <header className={styles.header}>
        <h2>Simulation #{simulation.id}</h2>
        <span className={styles.muted}>
          {playerLabel(simulation.player)} · {MODE_LABELS[simulation.mode]} · {horizonLabel(simulation.horizonMonths)} ·{' '}
          <span className={`${styles.badge} ${styles[`status_${simulation.status}`]}`}>
            {STATUS_LABELS[simulation.status]}
          </span>{' '}
          · {sessionLabel(simulation.sessionsElapsed).toLowerCase()}
          {simulation.startDate && ` · ${simulation.startDate} to ${simulation.horizonDate}`}
          {simulation.backtest &&
            ` · Backtest: top ${simulation.backtest.topN} of ${simulation.backtest.presetName}, rebalanced every ${simulation.backtest.rebalanceSessions} sessions`}
        </span>
      </header>
      <Banner review={review} />
      {review.errors.map((e) => (
        <p key={e} className={styles.error}>
          {e}
        </p>
      ))}

      {reveal?.status === 'ready' && <RevealSection reveal={reveal} mode={simulation.mode} />}

      {portfolio && (
        <section className={styles.section} aria-labelledby="holdings">
          <h3 id="holdings">Holdings</h3>
          <div className={styles.kpis}>
            <div className={styles.kpi}>
              <span className={styles.kpiLabel}>Total Value</span>
              <span className={styles.kpiValue}>{money(portfolio.totalValue, currency)}</span>
            </div>
            <div className={styles.kpi}>
              <span className={styles.kpiLabel}>Cash</span>
              <span className={styles.kpiValue}>{money(portfolio.cash, currency)}</span>
            </div>
            <div className={styles.kpi}>
              <span className={styles.kpiLabel}>Return on capital</span>
              <span className={`${styles.kpiValue} ${signClass(portfolio.totalReturnPct)}`}>
                {fmtReturn(portfolio.totalReturnPct)}
              </span>
            </div>
            <div className={styles.kpi}>
              <span className={styles.kpiLabel}>Performance Index</span>
              <span className={styles.kpiValue}>{portfolio.performanceIndex.toFixed(1)}</span>
            </div>
          </div>
          <HoldingsTable holdings={portfolio.holdings} currency={currency} blind={blind} disclosed={disclosed} />
          {portfolio.pendingOrders.length > 0 && (
            <>
              <h4>Pending orders</h4>
              <p className={styles.muted}>Placed on the Simulation Date; they fill at the next session's open.</p>
              <PendingOrdersTable orders={portfolio.pendingOrders} currency={currency} disclosed={disclosed} />
            </>
          )}
        </section>
      )}

      {transactions && (
        <TransactionsSection transactions={transactions} currency={currency} blind={blind} disclosed={disclosed} />
      )}

      {performance && <PerformanceSection performance={performance} disclosed={disclosed} />}
    </section>
  )
})
