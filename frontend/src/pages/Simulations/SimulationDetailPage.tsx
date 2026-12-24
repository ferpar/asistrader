import { useEffect, useMemo } from 'react'
import { observer } from '@legendapp/state/react'
import { useRouterStore, useSimulationStore } from '../../container/ContainerContext'
import { SessionLineChart } from '../../components/charts/SessionLineChart'
import { fmtMoney, fmtPct } from '../../components/portfolio/format'
import { signClass } from '../../components/portfolio/signClass'
import { disclosure, type Disclosure } from '../../domain/simulation/disclosure'
import type { SimulationReview } from '../../domain/simulation/SimulationStore'
import { MODE_LABELS, STATUS_LABELS, playerLabel } from '../../domain/simulation/types'
import { RevealSection } from './RevealSection'
import { fmtNumber, fmtReturn, horizonLabel } from './format'
import styles from './Simulations.module.css'

const KIND_LABELS = { buy: 'Buy', sell: 'Sell', deposit: 'Deposit', withdrawal: 'Withdrawal' } as const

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
      Session {session}
      {real && <span className={styles.disclosed}>{real}</span>}
    </>
  )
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
 * One Simulation under review: its Simulated Portfolio's Holdings, its
 * Transactions with their Rationales and its Performance Index, exactly as
 * its Player saw them; once revealed, the Reveal against the baselines and
 * what the aliases and sessions stood for. Read only through the Simulation
 * endpoints.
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
  const disclosed = useMemo(() => disclosure(review?.reveal ?? null), [review])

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
        <p className={styles.empty}>{loading ? 'Loading…' : 'Not found.'}</p>
      </section>
    )
  }

  const { simulation, portfolio, transactions, performance, reveal } = review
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
          · session {simulation.sessionsElapsed}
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
              <span className={styles.kpiValue}>{fmtMoney(portfolio.totalValue, currency)}</span>
            </div>
            <div className={styles.kpi}>
              <span className={styles.kpiLabel}>Cash</span>
              <span className={styles.kpiValue}>{fmtMoney(portfolio.cash, currency)}</span>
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
                      <td className={styles.num}>{fmtNumber(h.units, 4)}</td>
                      <td className={styles.num}>{fmtNumber(h.price)}</td>
                      <td className={styles.num}>{fmtMoney(h.value, currency)}</td>
                      <td className={styles.num}>{h.weight === null ? '—' : fmtPct(h.weight, 1)}</td>
                      <td className={`${styles.num} ${signClass(h.unrealizedGain)}`}>
                        {fmtMoney(h.unrealizedGain, currency)}
                        {h.unrealizedGainPct !== null && ` (${fmtReturn(h.unrealizedGainPct)})`}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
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
                    <td>{KIND_LABELS[tx.kind]}</td>
                    <td>
                      <Instrument label={tx.instrument} disclosed={disclosed} />
                    </td>
                    <td className={styles.num}>{fmtNumber(tx.units, 4)}</td>
                    <td className={styles.num}>{fmtNumber(tx.price)}</td>
                    <td className={styles.num}>{fmtMoney(tx.amount, currency)}</td>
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
          <SessionLineChart
            series={[
              {
                key: 'portfolio',
                label: 'Simulated Portfolio',
                color: 'var(--series-1)',
                points: performance.map((p) => ({ session: p.session, value: p.performanceIndex })),
              },
            ]}
            title="Performance Index"
            note="Growth of 100 from the Simulated Portfolio's returns, with Buys and Sells removed, up to the Simulation Date."
            emptyText="No Performance Index yet."
            sessionLabel={(session) =>
              performance.find((p) => p.session === session)?.date ?? disclosed.date(session) ?? `Session ${session}`
            }
          />
        </section>
      )}
    </section>
  )
})
