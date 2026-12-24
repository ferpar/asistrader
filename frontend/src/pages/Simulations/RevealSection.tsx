import { useCallback, useMemo } from 'react'
import { LevelLineChart, type LineSeries } from '../../components/charts/LevelLineChart'
import { fmtMoney } from '../../components/portfolio/format'
import { signClass } from '../../components/portfolio/signClass'
import { TRANSACTION_KIND_LABELS } from '../../domain/portfolio/types'
import {
  BASELINE_LABELS,
  sessionLabel,
  type RevealBaseline,
  type RevealReady,
  type SimulationMode,
} from '../../domain/simulation/types'
import { fmtReturn } from './format'
import styles from './Simulations.module.css'

const BASELINE_COLORS: Record<RevealBaseline['kind'], string> = {
  benchmark: 'var(--series-2)',
  equal_weight_universe: 'var(--series-3)',
  top_vigor: 'var(--series-4)',
}

const ORDER_STATUS_LABELS = { pending: 'Pending', filled: 'Filled', cancelled: 'Cancelled', unfilled: 'Unfilled' } as const

/** A baseline as the Reveal names it: the Benchmark by Symbol (a price return), the top N with its N. */
function baselineLabel(baseline: RevealBaseline, reveal: RevealReady): string {
  if (baseline.kind === 'benchmark') return `Benchmark ${reveal.benchmark.symbol} (price return)`
  if (baseline.kind === 'top_vigor' && reveal.instrumentsBought) return `Top ${reveal.instrumentsBought} by Vigor`
  return BASELINE_LABELS[baseline.kind]
}

/**
 * A revealed Simulation's Reveal: its return against the three baselines
 * (charted on the disclosed dates), what a Blind Simulation hid (the dates,
 * the Benchmark and the instrument behind each alias), the orders that
 * weren't filled with their Rationales (the filled ones are the
 * Transactions), and how it was scored. A top N by Vigor that didn't apply
 * (nothing bought) reads n/a.
 */
export function RevealSection({ reveal, mode }: { reveal: RevealReady; mode: SimulationMode }) {
  const dates = useMemo(() => new Map(reveal.sessions.map((s) => [s.session, s.date])), [reveal])
  const dateOf = useCallback((session: number) => dates.get(session) ?? sessionLabel(session), [dates])
  const formatTick = useCallback((x: number) => dateOf(Math.round(x)), [dateOf])
  const series = useMemo<LineSeries[]>(() => {
    const points = (index: number[]) => index.map((value, session) => ({ x: session, value, label: dateOf(session) }))
    return [
      { key: 'player', label: 'Simulated Portfolio', color: 'var(--series-1)', points: points(reveal.player.index) },
      ...reveal.baselines.flatMap((b) =>
        b.score === null
          ? []
          : [
              {
                key: b.kind,
                label: baselineLabel(b, reveal),
                color: BASELINE_COLORS[b.kind],
                dashed: b.kind !== 'benchmark',
                points: points(b.score.index),
              },
            ],
      ),
    ]
  }, [reveal, dateOf])

  const aliased = reveal.instruments.filter((i) => i.alias !== null)
  const notFilled = reveal.orders.filter((o) => o.status !== 'filled')

  return (
    <section className={styles.section} aria-labelledby="reveal">
      <h3 id="reveal">Reveal</h3>
      <p>
        From <strong>{reveal.startDate}</strong> to <strong>{reveal.endDate}</strong>, against{' '}
        <strong>
          {reveal.benchmark.symbol}
          {reveal.benchmark.name && ` (${reveal.benchmark.name})`}
        </strong>
        {reveal.benchmark.alias && <span className={styles.muted}> — shown as {reveal.benchmark.alias}</span>}.
      </p>
      <div className={styles.kpis}>
        <div className={styles.kpi}>
          <span className={styles.kpiLabel}>Total return</span>
          <span className={`${styles.kpiValue} ${signClass(reveal.player.totalReturn)}`}>
            {fmtReturn(reveal.player.totalReturn)}
          </span>
        </div>
        {reveal.baselines.map((b) => (
          <div key={b.kind} className={styles.kpi}>
            <span className={styles.kpiLabel}>vs {baselineLabel(b, reveal)}</span>
            {b.applicable ? (
              <>
                <span className={`${styles.kpiValue} ${signClass(b.excessReturn ?? 0)}`}>{fmtReturn(b.excessReturn)}</span>
                <span className={styles.muted}>its return {fmtReturn(b.score?.totalReturn)}</span>
              </>
            ) : (
              <>
                <span className={`${styles.kpiValue} ${styles.muted}`}>n/a</span>
                <span className={styles.muted}>Nothing was bought</span>
              </>
            )}
          </div>
        ))}
      </div>
      <LevelLineChart
        series={series}
        title="Reveal: Simulated Portfolio against the baselines"
        caption="Growth of 100 from the start date, each bought with the same capital and fee. The Benchmark is a price return; the rest total return."
        xScale="linear"
        xTicks={6}
        formatX={formatTick}
      />
      {mode === 'blind' && aliased.length > 0 && (
        <>
          <h4>Instruments disclosed</h4>
          <div className={styles.tableWrap}>
            <table className={styles.table}>
              <thead>
                <tr>
                  <th>Shown as</th>
                  <th>Symbol</th>
                  <th>Name</th>
                </tr>
              </thead>
              <tbody>
                {aliased.map((i) => (
                  <tr key={i.symbol}>
                    <td>{i.alias}</td>
                    <td>{i.symbol}</td>
                    <td>{i.name ?? '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
      {notFilled.length > 0 && (
        <>
          <h4>Orders not filled</h4>
          <div className={styles.tableWrap}>
            <table className={styles.table}>
              <thead>
                <tr>
                  <th>Placed</th>
                  <th>Side</th>
                  <th>Instrument</th>
                  <th className={styles.num}>Amount</th>
                  <th>Status</th>
                  <th>Rationale</th>
                </tr>
              </thead>
              <tbody>
                {notFilled.map((o) => (
                  <tr key={o.id}>
                    <td>{o.placedDate}</td>
                    <td>{TRANSACTION_KIND_LABELS[o.side]}</td>
                    <td>
                      {o.instrument.symbol}
                      {o.instrument.alias && <span className={styles.disclosed}>shown as {o.instrument.alias}</span>}
                    </td>
                    <td className={styles.num}>{o.amount ? fmtMoney(o.amount.toNumber(), reveal.currency) : '—'}</td>
                    <td>
                      {ORDER_STATUS_LABELS[o.status]}
                      {o.note && <span className={styles.disclosed}>{o.note}</span>}
                    </td>
                    <td className={styles.rationale}>{o.rationale ?? <span className={styles.muted}>—</span>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
      <ul className={styles.statements}>
        {reveal.statements.map((s) => (
          <li key={s}>{s}</li>
        ))}
      </ul>
    </section>
  )
}
