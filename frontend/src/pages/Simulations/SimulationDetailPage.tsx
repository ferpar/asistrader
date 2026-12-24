import { useCallback, useEffect, useMemo } from 'react'
import { observer } from '@legendapp/state/react'
import { useRouterStore, useSimulationStore } from '../../container/ContainerContext'
import { LevelLineChart } from '../../components/charts/LevelLineChart'
import { fmtMoney, fmtPct } from '../../components/portfolio/format'
import { signClass } from '../../components/portfolio/signClass'
import { TRANSACTION_KIND_LABELS } from '../../domain/portfolio/types'
import type { Decimal } from '../../domain/shared/Decimal'
import { disclosure, type Disclosure } from '../../domain/simulation/disclosure'
import type { SimulationReview } from '../../domain/simulation/SimulationStore'
import {
  MODE_LABELS,
  STATUS_LABELS,
  playerLabel,
  sessionLabel,
  type SimulationOrder,
} from '../../domain/simulation/types'
import { fmtOptionalPct, fmtPrice, fmtUnits } from '../Portfolio/format'
import { RevealSection } from './RevealSection'
import { SimulationPlayPage } from './SimulationPlayPage'
import { isPlayable } from '../../domain/simulation/play'
import { fmtReturn, horizonLabel } from './format'
import styles from './Simulations.module.css'

const money = (value: Decimal, currency: string) => fmtMoney(value.toNumber(), currency)

/** A label as the Player saw it, and, once revealed, the instrument it stood for. */
function Instrument({ label, disclosed }: { label: string | null; disclosed: Disclosure }) {
  if (label === null) return <>—</>
  const real = disclosed.instrument(label)
  return (
    <>
      {label}
      {real && real.symbol !== label && (
        <span className={styles.disclosed}>
          {real.symbol}
          {real.name && ` · ${real.name}`}
        </span>
      )}
      {real && real.symbol === label && real.name && <span className={styles.disclosed}>{real.name}</span>}
    </>
  )
}

/** A day as the Player saw it (a date when Named, a session count when Blind), with its disclosed date once revealed. */
function Day({ session, date, disclosed }: { session: number; date: string | null; disclosed: Disclosure }) {
  if (date) return <>{date}</>
  const real = disclosed.date(session)
  return (
    <>
      {sessionLabel(session)}
      {real && <span className={styles.disclosed}>{real}</span>}
    </>
  )
}

/** What an order asks for, as its Player placed it. */
function orderSize(order: SimulationOrder, currency: string): string {
  if (order.amount) return money(order.amount, currency)
  if (order.fraction !== null) return `${fmtPct(order.fraction, 0)} of the holding`
  return `${fmtUnits(order.units)} units`
}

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
  }, [store, simulationId])

  const review = store.review$.get()
  const loading = store.reviewLoading$.get()
  const error = store.reviewError$.get()
  const reveal = review?.reveal ?? null
  const performance = review?.performance ?? null
  const disclosed = useMemo(() => disclosure(reveal), [reveal])
  const shownDates = useMemo(
    () => new Map((performance ?? []).flatMap((p) => (p.date ? [[p.session, p.date] as const] : []))),
    [performance],
  )
  const formatSession = useCallback(
    (session: number) => shownDates.get(session) ?? disclosed.date(session) ?? sessionLabel(session),
    [shownDates, disclosed],
  )
  const formatTick = useCallback((x: number) => formatSession(Math.round(x)), [formatSession])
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

  const { simulation, portfolio, transactions } = review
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
          {portfolio.holdings.length === 0 ? (
            <p className={styles.empty}>Nothing held.</p>
          ) : (
            <div className={styles.tableWrap}>
              <table className={styles.table}>
                <thead>
                  <tr>
                    <th>Instrument</th>
                    <th className={styles.num}>Units</th>
                    <th className={styles.num}>{blind ? 'Price (rebased)' : 'Price'}</th>
                    <th className={styles.num}>Value</th>
                    <th className={styles.num}>Weight</th>
                    <th className={styles.num}>Gain</th>
                  </tr>
                </thead>
                <tbody>
                  {portfolio.holdings.map((h) => (
                    <tr key={h.instrument}>
                      <td>
                        <Instrument label={h.instrument} disclosed={disclosed} />
                        {h.name && <span className={styles.disclosed}>{h.name}</span>}
                      </td>
                      <td className={styles.num}>{fmtUnits(h.units)}</td>
                      <td className={styles.num}>{fmtPrice(h.price)}</td>
                      <td className={styles.num}>{money(h.value, currency)}</td>
                      <td className={styles.num}>{fmtOptionalPct(h.weight)}</td>
                      <td className={`${styles.num} ${signClass(h.unrealizedGain.toNumber())}`}>
                        {money(h.unrealizedGain, currency)}
                        {h.unrealizedGainPct !== null && ` (${fmtReturn(h.unrealizedGainPct)})`}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {portfolio.pendingOrders.length > 0 && (
            <>
              <h4>Pending orders</h4>
              <p className={styles.muted}>Placed on the Simulation Date; they fill at the next session's open.</p>
              <div className={styles.tableWrap}>
                <table className={styles.table}>
                  <thead>
                    <tr>
                      <th>Placed</th>
                      <th>Side</th>
                      <th>Instrument</th>
                      <th className={styles.num}>Size</th>
                      <th>Rationale</th>
                    </tr>
                  </thead>
                  <tbody>
                    {portfolio.pendingOrders.map((o) => (
                      <tr key={o.id}>
                        <td>
                          <Day session={o.placedSession} date={o.placedDate} disclosed={disclosed} />
                        </td>
                        <td>{TRANSACTION_KIND_LABELS[o.side]}</td>
                        <td>
                          <Instrument label={o.instrument} disclosed={disclosed} />
                        </td>
                        <td className={styles.num}>{orderSize(o, currency)}</td>
                        <td className={styles.rationale}>{o.rationale ?? <span className={styles.muted}>—</span>}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </section>
      )}

      {transactions && (
        <section className={styles.section} aria-labelledby="transactions">
          <h3 id="transactions">Transactions</h3>
          <div className={styles.tableWrap}>
            <table className={styles.table}>
              <thead>
                <tr>
                  <th>Day</th>
                  <th>Kind</th>
                  <th>Instrument</th>
                  <th className={styles.num}>Units</th>
                  <th className={styles.num}>{blind ? 'Price (rebased)' : 'Price'}</th>
                  <th className={styles.num}>Amount</th>
                  <th>Rationale</th>
                </tr>
              </thead>
              <tbody>
                {transactions.map((tx) => (
                  <tr key={tx.id}>
                    <td>
                      <Day session={tx.session} date={tx.date} disclosed={disclosed} />
                    </td>
                    <td>{TRANSACTION_KIND_LABELS[tx.kind]}</td>
                    <td>
                      <Instrument label={tx.instrument} disclosed={disclosed} />
                    </td>
                    <td className={styles.num}>{fmtUnits(tx.units)}</td>
                    <td className={styles.num}>{fmtPrice(tx.price)}</td>
                    <td className={styles.num}>{money(tx.amount, currency)}</td>
                    <td className={styles.rationale}>{tx.rationale ?? <span className={styles.muted}>—</span>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {performance && (
        <section className={styles.section} aria-labelledby="performance">
          <h3 id="performance">Performance</h3>
          <LevelLineChart
            series={[
              {
                key: 'portfolio',
                label: 'Simulated Portfolio',
                color: 'var(--series-1)',
                points: performance.map((p) => ({
                  x: p.session,
                  value: p.performanceIndex,
                  label: formatSession(p.session),
                })),
              },
            ]}
            title="Performance Index"
            caption="Growth of 100 from the Simulated Portfolio's returns, with Buys and Sells removed, up to the Simulation Date."
            emptyText="No Performance Index yet."
            xScale="linear"
            xTicks={6}
            formatX={formatTick}
          />
        </section>
      )}
    </section>
  )
})
