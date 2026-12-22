import { Fragment, useMemo, useState } from 'react'
import { useTopN } from '../../hooks/useTopN'
import { ShowMore } from '../../components/table/ShowMore'
import { fmtMoney } from '../../components/portfolio/format'
import { signClass } from '../../components/portfolio/signClass'
import { closedLotsBySell, closedLotTotals } from '../../domain/portfolio/closedLots'
import { priceOutside } from '../../domain/portfolio/priceCheck'
import {
  TRANSACTION_KIND_LABELS,
  type ClosedLot,
  type Portfolio,
  type PortfolioTransaction,
  type TransactionInput,
} from '../../domain/portfolio/types'
import { TransactionForm } from './TransactionForm'
import { describeOutside } from './priceCheckText'
import { fmtDate, fmtOptionalPct, fmtPrice, fmtUnits } from './format'
import styles from './Portfolio.module.css'

/** Rows shown before "Show all", as on the Trades table. */
export const TRANSACTION_ROW_LIMIT = 25

interface TransactionsTableProps {
  portfolio: Portfolio
  /** In date order, oldest first, as the store holds them. */
  transactions: PortfolioTransaction[]
  /** The summary's Closed Lots: what each Sell consumed. Empty until loaded. */
  closedLots: readonly ClosedLot[]
  heldTickers: string[]
  onUpdate: (transactionId: number, input: TransactionInput) => Promise<void>
  onDelete: (transaction: PortfolioTransaction) => void
}

/** Columns of a Transaction row. */
const COLUMNS = 10

const sellLabel = (tx: PortfolioTransaction) => `the Sell of ${tx.ticker} on ${fmtDate(tx.date)}`

/** The Portfolio's Transactions, newest first, editable in place. Only the
 *  newest {@link TRANSACTION_ROW_LIMIT} are shown until the user asks for all.
 *  A Sell shows its Realized Gain, and expands into the Lots it consumed
 *  (its Closed Lots), which add up to it. Each kind has its own badge; a
 *  Deposit or Withdrawal shows its amount (in Portfolio currency) and note
 *  where a Buy or Sell shows its instrument, and has no Closed Lots. A Buy
 *  or Sell whose price is outside its session's range is flagged (#134), and
 *  the flags are counted above the table. */
export function TransactionsTable({
  portfolio,
  transactions,
  closedLots,
  heldTickers,
  onUpdate,
  onDelete,
}: TransactionsTableProps) {
  const [editingId, setEditingId] = useState<number | null>(null)
  const [expanded, setExpanded] = useState<ReadonlySet<number>>(new Set())
  const bySell = useMemo(() => closedLotsBySell(closedLots), [closedLots])
  const newestFirst = [...transactions].reverse()
  const top = useTopN(newestFirst, TRANSACTION_ROW_LIMIT)
  const ccy = portfolio.currency
  const flagged = useMemo(() => {
    const today = new Date()
    const outside = new Map<number, string>()
    for (const tx of transactions) {
      if (tx.ticker === null || tx.price === null) continue
      const verdict = priceOutside(tx.price.toNumber(), tx.session, tx.date, today)
      if (verdict) outside.set(tx.id, `Price is ${describeOutside(verdict, tx.ticker)}`)
    }
    return outside
  }, [transactions])

  const toggle = (id: number) =>
    setExpanded((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })

  if (transactions.length === 0) return <p className={styles.empty}>No Transactions yet.</p>

  return (
    <div className={styles.tableWrap}>
      {flagged.size > 0 && (
        <p className={styles.priceFlagCount} role="status">
          ⚠{' '}
          {flagged.size === 1
            ? "1 Transaction has a price outside its session's range"
            : `${flagged.size} Transactions have prices outside their session's range`}
        </p>
      )}
      <table className={styles.table}>
        <thead>
          <tr>
            <th>Date</th>
            <th>Kind</th>
            <th>Ticker / Note</th>
            <th className={styles.num}>Units</th>
            <th className={styles.num}>Price</th>
            <th className={styles.num}>Fees</th>
            <th className={styles.num}>FX rate</th>
            <th className={styles.num}>Amount ({ccy})</th>
            <th className={styles.num} title="A Sell's proceeds net of fees minus the cost of the Lots it consumed">
              Realized Gain
            </th>
            <th />
          </tr>
        </thead>
        <tbody>
          {top.visible.map((tx) =>
            editingId === tx.id ? (
              <tr key={tx.id}>
                <td colSpan={COLUMNS}>
                  <TransactionForm
                    portfolio={portfolio}
                    heldTickers={heldTickers}
                    initial={tx}
                    onSubmit={async (input) => {
                      await onUpdate(tx.id, input)
                      setEditingId(null)
                    }}
                    onCancel={() => setEditingId(null)}
                  />
                </td>
              </tr>
            ) : (
              <Fragment key={tx.id}>
              <tr>
                <td>
                  {bySell.has(tx.id) && (
                    <button
                      type="button"
                      className={styles.lotToggle}
                      aria-expanded={expanded.has(tx.id)}
                      aria-label={`${expanded.has(tx.id) ? 'Hide' : 'Show'} the Lots consumed by ${sellLabel(tx)}`}
                      onClick={() => toggle(tx.id)}
                    >
                      {expanded.has(tx.id) ? '▾' : '▸'}
                    </button>
                  )}
                  {fmtDate(tx.date)}
                </td>
                <td>
                  <span className={`${styles.kindBadge} ${styles[`kind_${tx.kind}`]}`}>
                    {TRANSACTION_KIND_LABELS[tx.kind]}
                  </span>
                </td>
                {tx.ticker === null ? (
                  <>
                    <td className={styles.note}>{tx.note ?? ''}</td>
                    <td className={styles.num}>—</td>
                    <td className={styles.num}>—</td>
                    <td className={styles.num}>—</td>
                    <td className={styles.num}>—</td>
                    <td className={styles.num}>{fmtPrice(tx.amount)}</td>
                  </>
                ) : (
                  <>
                    <td>{tx.ticker}</td>
                    <td className={styles.num}>{fmtUnits(tx.units)}</td>
                    <td className={styles.num}>
                      {flagged.has(tx.id) && (
                        <span className={styles.priceFlag} role="img" aria-label={flagged.get(tx.id)} title={flagged.get(tx.id)}>
                          ⚠
                        </span>
                      )}
                      {fmtPrice(tx.price)}
                    </td>
                    <td className={styles.num}>{fmtPrice(tx.fees)}</td>
                    <td className={styles.num}>{tx.fxRate === null ? 'stored' : fmtPrice(tx.fxRate)}</td>
                    <td className={styles.num}>—</td>
                  </>
                )}
                <RealizedGainCell tx={tx} parts={bySell.get(tx.id)} currency={ccy} />
                <td className={styles.num}>
                  <button
                    type="button"
                    className={`${styles.iconButton} ${styles.editButton}`}
                    aria-label={`Edit Transaction ${tx.id}`}
                    onClick={() => setEditingId(tx.id)}
                  >
                    ✎
                  </button>
                  <button
                    type="button"
                    className={styles.iconButton}
                    aria-label={`Delete Transaction ${tx.id}`}
                    onClick={() => onDelete(tx)}
                  >
                    ✕
                  </button>
                </td>
              </tr>
              {expanded.has(tx.id) && bySell.has(tx.id) && (
                <tr className={styles.lotRow}>
                  <td colSpan={COLUMNS} className={styles.sellBreakdown}>
                    <SellBreakdown label={sellLabel(tx)} parts={bySell.get(tx.id)!} currency={ccy} />
                  </td>
                </tr>
              )}
              </Fragment>
            ),
          )}
        </tbody>
      </table>
      {top.canExpand && <ShowMore expanded={top.expanded} total={top.total} onToggle={top.toggle} />}
    </div>
  )
}

/** A Sell's Realized Gain: the sum of its Closed Lots ('—' until they are
 *  loaded). Blank for any other kind. */
function RealizedGainCell({
  tx,
  parts,
  currency,
}: {
  tx: PortfolioTransaction
  parts: ClosedLot[] | undefined
  currency: string
}) {
  if (tx.kind !== 'sell') return <td />
  if (!parts) return <td className={styles.num}>—</td>
  const gain = closedLotTotals(parts).realizedGain.toNumber()
  return <td className={`${styles.num} ${signClass(gain)}`}>{fmtMoney(gain, currency)}</td>
}

/** The Lots one Sell consumed, oldest first: units (split-adjusted), cost,
 *  share of the proceeds and Realized Gain, with their total under two or more. */
function SellBreakdown({ label, parts, currency }: { label: string; parts: ClosedLot[]; currency: string }) {
  const total = closedLotTotals(parts)
  const gainCell = (gain: number, pct: number | null) => (
    <td className={`${styles.num} ${signClass(gain)}`}>
      {fmtMoney(gain, currency)} <small>({fmtOptionalPct(pct)})</small>
    </td>
  )
  return (
    <table className={styles.breakdownTable} aria-label={`Lots consumed by ${label}`}>
      <thead>
        <tr>
          <th>Lot</th>
          <th className={styles.num} title="Units consumed, split-adjusted">Units</th>
          <th className={styles.num} title="Buy price, split-adjusted">Buy price</th>
          <th className={styles.num} title="Cost of the units consumed, fees included">Cost</th>
          <th className={styles.num} title="This Lot's share of the Sell's proceeds net of fees">Proceeds</th>
          <th className={styles.num}>Realized Gain</th>
          <th className={styles.num}>Days held</th>
        </tr>
      </thead>
      <tbody>
        {parts.map((part, i) => (
          <tr key={i}>
            <td>Lot {fmtDate(part.buyDate)}</td>
            <td className={styles.num}>{fmtUnits(part.units)}</td>
            <td className={styles.num}>
              {fmtPrice(part.buyPrice)} <span className={styles.muted}>{part.currency}</span>
            </td>
            <td className={styles.num}>{fmtMoney(part.cost.toNumber(), currency)}</td>
            <td className={styles.num}>{fmtMoney(part.proceeds.toNumber(), currency)}</td>
            {gainCell(part.realizedGain.toNumber(), part.realizedGainPct)}
            <td className={styles.num}>{part.daysHeld}</td>
          </tr>
        ))}
      </tbody>
      {parts.length > 1 && (
        <tfoot>
          <tr>
            <td>Total</td>
            <td className={styles.num}>{fmtUnits(total.units)}</td>
            <td />
            <td className={styles.num}>{fmtMoney(total.cost.toNumber(), currency)}</td>
            <td className={styles.num}>{fmtMoney(total.proceeds.toNumber(), currency)}</td>
            {gainCell(total.realizedGain.toNumber(), total.realizedGainPct)}
            <td />
          </tr>
        </tfoot>
      )}
    </table>
  )
}
