import { useCallback, useMemo, type ReactNode } from 'react'
import { LevelLineChart } from '../../components/charts/LevelLineChart'
import { signClass } from '../../components/portfolio/signClass'
import { TRANSACTION_KIND_LABELS } from '../../domain/portfolio/types'
import type { Disclosure } from '../../domain/simulation/disclosure'
import {
  sessionLabel,
  type PerformancePoint,
  type SimulationHolding,
  type SimulationOrder,
  type SimulationTransaction,
} from '../../domain/simulation/types'
import { fmtOptionalPct, fmtPrice, fmtUnits } from '../Portfolio/format'
import { fmtReturn, money, orderSize } from './format'
import styles from './Simulations.module.css'

/**
 * The parts of a Simulation shown both while it is played and under review:
 * its Holdings, pending orders, Transactions with their Rationales and its
 * Performance Index, as its Player sees them; once revealed, with what
 * aliases and sessions stood for (`disclosed`; nothing before the Reveal).
 */

/** A label as the Player saw it, and, once revealed, the instrument it stood for. */
export function Instrument({ label, disclosed }: { label: string | null; disclosed: Disclosure }) {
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
export function Day({ session, date, disclosed }: { session: number; date: string | null; disclosed: Disclosure }) {
  if (date) return <>{date}</>
  const real = disclosed.date(session)
  return (
    <>
      {sessionLabel(session)}
      {real && <span className={styles.disclosed}>{real}</span>}
    </>
  )
}

interface HoldingsTableProps {
  holdings: SimulationHolding[]
  currency: string
  blind: boolean
  disclosed: Disclosure
  /** A choice per holding (Sell, while playing), in a last column. */
  action?: (holding: SimulationHolding) => ReactNode
}

export function HoldingsTable({ holdings, currency, blind, disclosed, action }: HoldingsTableProps) {
  if (holdings.length === 0) return <p className={styles.empty}>Nothing held.</p>
  return (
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
            {action && <th />}
          </tr>
        </thead>
        <tbody>
          {holdings.map((h) => (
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
              {action && <td>{action(h)}</td>}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

interface PendingOrdersTableProps {
  orders: SimulationOrder[]
  currency: string
  disclosed: Disclosure
  /** A choice per order (Cancel, while playing), in a last column. */
  action?: (order: SimulationOrder) => ReactNode
}

/** Orders placed on the Simulation Date, with their Rationales; they fill at the next session's open. */
export function PendingOrdersTable({ orders, currency, disclosed, action }: PendingOrdersTableProps) {
  return (
    <div className={styles.tableWrap}>
      <table className={styles.table}>
        <thead>
          <tr>
            <th>Placed</th>
            <th>Side</th>
            <th>Instrument</th>
            <th className={styles.num}>Size</th>
            <th>Rationale</th>
            {action && <th />}
          </tr>
        </thead>
        <tbody>
          {orders.map((o) => (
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
              {action && <td>{action(o)}</td>}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

interface TransactionsSectionProps {
  transactions: SimulationTransaction[]
  currency: string
  blind: boolean
  disclosed: Disclosure
}

/** The Simulated Portfolio's Transactions, each Buy and Sell with its Rationale. */
export function TransactionsSection({ transactions, currency, blind, disclosed }: TransactionsSectionProps) {
  return (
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
  )
}

/** The Performance Index by session, up to the Simulation Date: dated when Named, or once revealed. */
export function PerformanceSection({ performance, disclosed }: { performance: PerformancePoint[]; disclosed: Disclosure }) {
  const shownDates = useMemo(
    () => new Map(performance.flatMap((p) => (p.date ? [[p.session, p.date] as const] : []))),
    [performance],
  )
  const formatSession = useCallback(
    (session: number) => shownDates.get(session) ?? disclosed.date(session) ?? sessionLabel(session),
    [shownDates, disclosed],
  )
  const formatTick = useCallback((x: number) => formatSession(Math.round(x)), [formatSession])
  return (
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
  )
}
