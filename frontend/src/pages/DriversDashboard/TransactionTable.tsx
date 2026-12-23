import type { TradeIrr } from '../../domain/irr/types'
import { useMultiSort, useSortedRows } from '../../hooks/useMultiSort'
import { useTopN } from '../../hooks/useTopN'
import { fmtMoney, fmtPct, fmtXirr } from '../../components/portfolio/format'
import { signClass } from '../../components/portfolio/signClass'
import { SortableTh } from '../../components/table/SortableTh'
import { ShowMore } from '../../components/table/ShowMore'
import { QuoteValue } from '../../components/QuoteTime'
import shared from './shared.module.css'

const ROW_LIMIT = 12

type TxnKey =
  | 'ticker'
  | 'ordered'
  | 'closed'
  | 'days'
  | 'investment'
  | 'profit'
  | 'fxDrift'
  | 'return'
  | 'tir'
  | 'xirr'

function txnValue(r: TradeIrr, key: TxnKey) {
  switch (key) {
    case 'ticker':
      return r.ticker
    case 'ordered':
      return r.dateOrdered
    case 'closed':
      return r.exitDate
    case 'days':
      return r.holdingDays
    case 'investment':
      return r.investmentBase
    case 'profit':
      return r.profitBase
    case 'fxDrift':
      return r.fxDriftBase
    case 'return':
      return r.returnPct
    case 'tir':
      return r.tir
    case 'xirr':
      return r.xirr
  }
}

export function TransactionTable({ rows, ccy }: { rows: TradeIrr[]; ccy: string }) {
  const sort = useMultiSort<TxnKey>([{ key: 'closed', dir: 'desc' }])
  const sorted = useSortedRows(rows, sort.terms, txnValue)
  const top = useTopN(sorted, ROW_LIMIT)
  // An open trade's figures are marked at a Quote (closed ones: quoteAsOf null).
  const now = new Date()
  if (rows.length === 0) {
    return <p className={shared.empty}>No transactions in this view.</p>
  }
  return (
    <div className={shared.tableWrap}>
      <table className={shared.table}>
        <thead>
          <tr>
            <SortableTh label="Ticker" sortKey="ticker" sort={sort} />
            <SortableTh label="Ordered" sortKey="ordered" sort={sort} />
            <SortableTh label="Closed" sortKey="closed" sort={sort} />
            <SortableTh label="Days" sortKey="days" numeric sort={sort} />
            <SortableTh label="Investment" sortKey="investment" numeric sort={sort} />
            <SortableTh label="Profit" sortKey="profit" numeric sort={sort} />
            <SortableTh label="FX drift" sortKey="fxDrift" numeric sort={sort} />
            <SortableTh label="Return %" sortKey="return" numeric sort={sort} />
            <SortableTh label="TIR" sortKey="tir" numeric sort={sort} />
            <SortableTh label="XIRR" sortKey="xirr" numeric sort={sort} />
          </tr>
        </thead>
        <tbody>
          {top.visible.map((r) => (
            <tr key={r.tradeId}>
              <td>
                <span className={shared.ticker}>{r.ticker}</span>
                <span className={shared.muted}> · {r.currency}</span>
                {r.tickerName && <span className={shared.muted}> · {r.tickerName}</span>}
              </td>
              <td>{r.dateOrdered ?? '—'}</td>
              <td>{r.exitDate ?? '—'}</td>
              <td className={shared.num}>{r.holdingDays}</td>
              <td className={shared.num}>{fmtMoney(r.investmentBase, ccy)}</td>
              <td className={`${shared.num} ${signClass(r.profitBase)}`}>
                <QuoteValue asOf={r.quoteAsOf} now={now}>{fmtMoney(r.profitBase, ccy)}</QuoteValue>
              </td>
              <td className={`${shared.num} ${signClass(r.fxDriftBase)}`}>
                <QuoteValue asOf={r.quoteAsOf} now={now}>
                  {r.currency === ccy ? '—' : fmtMoney(r.fxDriftBase, ccy)}
                </QuoteValue>
              </td>
              <td className={`${shared.num} ${signClass(r.returnPct)}`}>
                <QuoteValue asOf={r.quoteAsOf} now={now}>{fmtPct(r.returnPct)}</QuoteValue>
              </td>
              <td className={`${shared.num} ${signClass(r.tir)}`}>
                <QuoteValue asOf={r.quoteAsOf} now={now}>{fmtPct(r.tir)}</QuoteValue>
              </td>
              <td className={shared.num}>
                <QuoteValue asOf={r.quoteAsOf} now={now}>{fmtXirr(r.xirr)}</QuoteValue>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {top.canExpand && <ShowMore expanded={top.expanded} total={top.total} onToggle={top.toggle} />}
    </div>
  )
}
