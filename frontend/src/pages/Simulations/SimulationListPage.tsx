import { useEffect, useState } from 'react'
import { observer } from '@legendapp/state/react'
import { useRouterStore, useSimulationStore } from '../../container/ContainerContext'
import { signClass } from '../../components/portfolio/signClass'
import {
  BASELINE_KINDS,
  BASELINE_LABELS,
  MODE_LABELS,
  STATUS_LABELS,
  playerLabel,
  type BaselineKind,
  type Simulation,
} from '../../domain/simulation/types'
import { TrainingRecordSummary } from './TrainingRecordSummary'
import { StartSimulationForm } from './StartSimulationForm'
import { SelectionRulesPanel } from './SelectionRulesPanel'
import { fmtReturn, horizonLabel } from './format'
import styles from './Simulations.module.css'

/** A revealed Simulation's excess return over one baseline; blank before its Reveal. */
function Excess({ simulation, kind }: { simulation: Simulation; kind: BaselineKind }) {
  const baseline = simulation.reveal?.baselines.find((b) => b.kind === kind)
  if (!simulation.reveal) return <td className={styles.num} />
  if (!baseline || !baseline.applicable) {
    return (
      <td className={`${styles.num} ${styles.muted}`} title="Not applicable: nothing was bought">
        n/a
      </td>
    )
  }
  return <td className={`${styles.num} ${signClass(baseline.excessReturn ?? 0)}`}>{fmtReturn(baseline.excessReturn)}</td>
}

/**
 * The Simulations tab: every Simulation across the user's Players (themselves
 * and their agents), with status, Horizon and mode, and once revealed its
 * return and excess over each baseline; then the Training Record. A new
 * Simulation starts here and opens to be played (`SimulationPlayPage`).
 */
export const SimulationListPage = observer(function SimulationListPage() {
  const store = useSimulationStore()
  const router = useRouterStore()
  const [starting, setStarting] = useState(false)

  useEffect(() => {
    store.loadList()
  }, [store])

  const simulations = store.simulations$.get()
  const loading = store.listLoading$.get()
  const error = store.listError$.get()

  return (
    <section>
      <header className={styles.header}>
        <h2>Simulations</h2>
        {!starting && (
          <button type="button" className={styles.link} onClick={() => setStarting(true)}>
            + Start a Simulation
          </button>
        )}
      </header>
      {starting && (
        <StartSimulationForm
          onStarted={(simulation) => router.navigate(`/portfolio/simulations/${simulation.id}`)}
          onCancel={() => setStarting(false)}
        />
      )}
      <p className={styles.intro}>
        Simulations played by you and your agents, kept apart from your Portfolios. A running Simulation shows only what
        its Player sees; a revealed one shows how it did against the baselines.
      </p>

      <div className={styles.section}>
        {error && <p className={styles.error}>{error}</p>}
        {loading && simulations.length === 0 ? (
          <p className={styles.empty}>Loading…</p>
        ) : simulations.length === 0 ? (
          <p className={styles.empty}>No Simulations yet.</p>
        ) : (
          <div className={styles.tableWrap}>
            <table className={styles.table}>
              <thead>
                <tr>
                  <th>Simulation</th>
                  <th>Player</th>
                  <th>Mode</th>
                  <th>Horizon</th>
                  <th>Status</th>
                  <th className={styles.num}>Return</th>
                  {BASELINE_KINDS.map((kind) => (
                    <th key={kind} className={styles.num} title={`Excess return over the ${BASELINE_LABELS[kind]}`}>
                      vs {BASELINE_LABELS[kind]}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {simulations.map((s) => (
                  <tr key={s.id}>
                    <td>
                      <button
                        type="button"
                        className={styles.rowLink}
                        onClick={() => router.navigate(`/portfolio/simulations/${s.id}`)}
                      >
                        #{s.id}
                      </button>
                    </td>
                    <td>{playerLabel(s.player)}</td>
                    <td>{MODE_LABELS[s.mode]}</td>
                    <td>{horizonLabel(s.horizonMonths)}</td>
                    <td>
                      <span className={`${styles.badge} ${styles[`status_${s.status}`]}`}>{STATUS_LABELS[s.status]}</span>
                      {s.status === 'active' && <span className={styles.muted}> session {s.sessionsElapsed}</span>}
                    </td>
                    <td className={`${styles.num} ${s.reveal ? signClass(s.reveal.totalReturn) : ''}`}>
                      {s.reveal ? fmtReturn(s.reveal.totalReturn) : ''}
                    </td>
                    {BASELINE_KINDS.map((kind) => (
                      <Excess key={kind} simulation={s} kind={kind} />
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <SelectionRulesPanel />

      <TrainingRecordSummary record={store.trainingRecord$.get()} error={store.recordError$.get()} />
    </section>
  )
})
