import { signClass } from '../../components/portfolio/signClass'
import { fmtPct } from '../../components/portfolio/format'
import {
  BASELINE_KINDS,
  BASELINE_LABELS,
  playerKey,
  playerLabel,
  type TrainingRecord,
  type TrainingRecordBaseline,
} from '../../domain/simulation/types'
import { fmtReturn, horizonLabel } from './format'
import styles from './Simulations.module.css'

function BaselineCell({ baseline }: { baseline: TrainingRecordBaseline | undefined }) {
  if (!baseline || baseline.scored === 0) {
    return (
      <td className={`${styles.num} ${styles.muted}`} title="No Reveal it applied to">
        —
      </td>
    )
  }
  return (
    <td className={styles.num} title={`Average excess return; beaten ${baseline.beaten} of ${baseline.scored}`}>
      <span className={signClass(baseline.averageExcessReturn ?? 0)}>{fmtReturn(baseline.averageExcessReturn)}</span>
      <span className={styles.disclosed}>
        beat {baseline.beaten}/{baseline.scored}
        {baseline.beatRate !== null && ` (${fmtPct(baseline.beatRate, 0)})`}
      </span>
    </td>
  )
}

/**
 * The Training Record: per Player (you, then each agent; a revoked key
 * marked), per Horizon (and scoring method, named when there is more than
 * one), how many Reveals, the average return, and for each
 * baseline the average excess return and how often it was beaten. A Reveal
 * that couldn't be computed is listed with its reason, not counted; the top
 * N by Vigor counts only where it applied.
 */
export function TrainingRecordSummary({ record, error }: { record: TrainingRecord | null; error: string | null }) {
  // Reveals scored by different methods are kept apart; the method is named only when there is more than one.
  const methods = new Set(record?.players.flatMap((p) => p.horizons.map((h) => h.methodVersion)) ?? [])
  const showMethod = methods.size > 1
  return (
    <section className={styles.section} aria-labelledby="training-record">
      <h3 id="training-record">Training Record</h3>
      {error && <p className={styles.error}>{error}</p>}
      {record === null ? (
        !error && <p className={styles.empty}>Loading…</p>
      ) : (
        record.players.map(({ player, horizons }) => {
          const name = playerLabel(player)
          const failed = horizons.flatMap((h) =>
            h.simulations.filter((s) => s.status === 'reveal_failed').map((s) => ({ ...s, horizon: h.horizonMonths })),
          )
          return (
            <div key={playerKey(player)} className={styles.player} data-testid={`record-${name}`}>
              <h4>
                {name}
                {player.revoked && (
                  <span className={styles.muted}>{player.selectionRuleId != null ? ' (deleted)' : ' (revoked)'}</span>
                )}
              </h4>
              {horizons.length === 0 ? (
                <p className={styles.empty}>No Reveals yet.</p>
              ) : (
                <div className={styles.tableWrap}>
                  <table className={styles.table}>
                    <thead>
                      <tr>
                        <th>Horizon</th>
                        {showMethod && <th title="The scoring method's version">Method</th>}
                        <th className={styles.num}>Reveals</th>
                        <th className={styles.num}>Avg return</th>
                        {BASELINE_KINDS.map((kind) => (
                          <th key={kind} className={styles.num}>
                            vs {BASELINE_LABELS[kind]}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {horizons.map((h) => (
                        <tr key={`${h.horizonMonths}-${h.methodVersion}`}>
                          <td>{horizonLabel(h.horizonMonths)}</td>
                          {showMethod && <td>v{h.methodVersion}</td>}
                          <td className={styles.num}>
                            {h.reveals}
                            {h.failed > 0 && <span className={styles.disclosed}>{h.failed} failed</span>}
                          </td>
                          <td className={`${styles.num} ${signClass(h.averageTotalReturn ?? 0)}`}>
                            {fmtReturn(h.averageTotalReturn)}
                          </td>
                          {BASELINE_KINDS.map((kind) => (
                            <BaselineCell key={kind} baseline={h.baselines.find((b) => b.kind === kind)} />
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
              {failed.length > 0 && (
                <ul className={styles.muted}>
                  {failed.map((f) => (
                    <li key={f.simulationId}>
                      Simulation #{f.simulationId} ({horizonLabel(f.horizon)}), not scored: {f.failure}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )
        })
      )}
    </section>
  )
}
