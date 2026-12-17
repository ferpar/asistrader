import { useMemo, useState } from 'react'
import { observer } from '@legendapp/state/react'
import { useIndicatorStore } from '../../container/ContainerContext'
import { fmtMoney } from '../../components/portfolio/format'
import { signClass } from '../../components/portfolio/signClass'
import { SortableTh } from '../../components/table/SortableTh'
import { DockToggle } from '../../components/table/DockToggle'
import { MeasureCells, MeasureHeaders } from '../../components/table/MeasureCells'
import {
  isMeasureKey,
  measureValue,
  MEASURE_COLUMNS,
  type MeasureKey,
} from '../../components/table/measureColumns'
import { useMultiSort, useSortedRows, type Sortable } from '../../hooks/useMultiSort'
import {
  ASSET_CLASS_LABELS,
  type AssetClassChoice,
  type AssetClassSubtotal,
  type Holding,
} from '../../domain/portfolio/types'
import type { TickerIndicators } from '../../domain/radar/types'
import { fmtDate, fmtOptionalPct, fmtPrice, fmtUnits } from './format'
import { HoldingBasketLinks } from './HoldingBasketLinks'
import styles from './Portfolio.module.css'

type SortKey = 'ticker' | 'value' | 'weight' | 'daysOpen' | 'gain' | MeasureKey

/** Why a Holding's measures may be empty: still loading, or no indicator set for its ticker. */
type MeasureStatus = 'ready' | 'loading' | 'missing'

interface Row {
  holding: Holding
  /** The ticker's indicator set; undefined while it hasn't been measured. */
  indicators: TickerIndicators | undefined
  status: MeasureStatus
}

const OVERRIDE_CHOICES: AssetClassChoice[] = ['domestic_stock', 'international_stock', 'etf']

const fmtDays = (v: number | null) => (v === null ? '—' : v.toFixed(0))

function rowValue(row: Row, key: SortKey): Sortable {
  if (isMeasureKey(key)) return measureValue(row.indicators, key)
  switch (key) {
    case 'ticker':
      return row.holding.ticker
    case 'value':
      return row.holding.value.toNumber()
    case 'weight':
      return row.holding.weight
    case 'daysOpen':
      return row.holding.weightedDaysOpen
    case 'gain':
      return row.holding.unrealizedGainPct
  }
}

function emptyTitle(row: Row): string {
  if (row.status === 'loading') return 'Measuring…'
  if (row.status === 'missing') return 'Not measured yet: no market data loaded for this ticker'
  return row.indicators?.error ?? 'Not enough price history'
}

/**
 * Holdings grouped by Asset Class, each group headed by a subtotal row
 * (count, Invested, Portfolio Value, weight, Weighted Days Open, Unrealized
 * Gain). Per ticker: cost/value figures plus the shared measure columns (as
 * on the Basket tables) from the IndicatorStore (same values as the radar card).
 * Every column sorts within its group; shift-click adds a tie-breaker. The
 * Class column overrides a ticker's Asset Class (global, as tickers are).
 */
export const HoldingsTable = observer(function HoldingsTable({
  holdings,
  assetClasses,
  currency,
  onOverride,
}: {
  holdings: Holding[]
  assetClasses: AssetClassSubtotal[]
  currency: string
  /** Set (or clear, with null) a ticker's Asset Class override. */
  onOverride: (symbol: string, assetClass: AssetClassChoice | null) => Promise<void>
}) {
  const indicatorStore = useIndicatorStore()
  const indicators = indicatorStore.indicators$.get()
  const loading = indicatorStore.loading$.get()
  const [saving, setSaving] = useState<string | null>(null)
  const [docked, setDocked] = useState(true)
  /** Pinned-column classes for the Ticker and Class columns while docked. */
  const pin = (column: 'pinnedTicker' | 'pinnedClass' | 'pinnedGroup') =>
    docked ? `${styles.pinned} ${styles[column]}` : ''

  const rows = useMemo<Row[]>(() => {
    const bySymbol = new Map(indicators.map((ind) => [ind.symbol.toUpperCase(), ind]))
    return holdings.map((holding) => {
      const ind = bySymbol.get(holding.ticker.toUpperCase())
      return { holding, indicators: ind, status: ind ? 'ready' : loading ? 'loading' : 'missing' }
    })
  }, [holdings, indicators, loading])

  const sort = useMultiSort<SortKey>()
  const sorted = useSortedRows(rows, sort.terms, rowValue)

  const changeOverride = async (symbol: string, value: string) => {
    setSaving(symbol)
    try {
      await onOverride(symbol, value === '' ? null : (value as AssetClassChoice))
    } finally {
      setSaving(null)
    }
  }

  const th = (label: string, key: SortKey, title?: string) => (
    <SortableTh label={label} sortKey={key} sort={sort} numeric className={styles.num} title={title} />
  )

  const holdingRow = (row: Row) => {
    const h = row.holding
    const gain = h.unrealizedGain.toNumber()
    return (
      <tr key={h.ticker}>
        <td className={pin('pinnedTicker')}>
          <strong>{h.ticker}</strong>
          {h.name && (
            <div className={`${styles.muted} ${styles.holdingName}`} title={h.name}>
              {h.name}
            </div>
          )}
        </td>
        <td className={pin('pinnedClass')}>
          <select
            className={styles.classSelect}
            value={h.assetClassOverride ?? ''}
            disabled={saving === h.ticker}
            onChange={(e) => changeOverride(h.ticker, e.target.value)}
            title="Asset Class override (applies to this ticker everywhere)"
            aria-label={`Asset Class of ${h.ticker}`}
          >
            <option value="">Auto</option>
            {OVERRIDE_CHOICES.map((choice) => (
              <option key={choice} value={choice}>
                {ASSET_CLASS_LABELS[choice]}
              </option>
            ))}
          </select>
        </td>
        <td className={styles.num}>{fmtUnits(h.units)}</td>
        <td className={styles.num} title={fmtDate(h.lastPriceDate)}>
          {fmtPrice(h.lastPrice)} <span className={styles.muted}>{h.currency}</span>
        </td>
        <td className={styles.num}>{fmtMoney(h.cost.toNumber(), currency)}</td>
        <td className={styles.num}>{fmtMoney(h.value.toNumber(), currency)}</td>
        <td className={styles.num}>{fmtOptionalPct(h.weight)}</td>
        <td className={styles.num}>{fmtDays(h.weightedDaysOpen)}</td>
        <td className={`${styles.num} ${signClass(gain)}`}>
          {fmtMoney(gain, currency)} <small>({fmtOptionalPct(h.unrealizedGainPct)})</small>
        </td>
        <MeasureCells
          indicators={row.indicators}
          className={styles.num}
          emptyClassName={styles.muted}
          emptyText={row.status === 'loading' ? '…' : '—'}
          emptyTitle={emptyTitle(row)}
        />
        <td>
          <HoldingBasketLinks baskets={h.baskets} />
        </td>
      </tr>
    )
  }

  const subtotalRow = (group: AssetClassSubtotal) => {
    const gain = group.unrealizedGain.toNumber()
    return (
      <tr className={styles.subtotal}>
        {/* The label spans the two pinned columns, so it stays in view too. */}
        <td colSpan={2} className={pin('pinnedGroup')}>
          {ASSET_CLASS_LABELS[group.assetClass]}{' '}
          <span className={styles.muted}>
            ({group.count} {group.count === 1 ? 'Holding' : 'Holdings'})
          </span>
        </td>
        <td colSpan={2} />
        <td className={styles.num}>{fmtMoney(group.invested.toNumber(), currency)}</td>
        <td className={styles.num}>{fmtMoney(group.portfolioValue.toNumber(), currency)}</td>
        <td className={styles.num}>{fmtOptionalPct(group.weight)}</td>
        <td className={styles.num}>{fmtDays(group.weightedDaysOpen)}</td>
        <td className={`${styles.num} ${signClass(gain)}`}>
          {fmtMoney(gain, currency)} <small>({fmtOptionalPct(group.unrealizedGainPct)})</small>
        </td>
        {/* The measures and the Baskets column stay blank. */}
        <td colSpan={MEASURE_COLUMNS.length + 1} />
      </tr>
    )
  }

  return (
    <>
    <DockToggle docked={docked} onChange={setDocked} />
    <div className={styles.tableWrap}>
      <table className={styles.table}>
        <thead>
          <tr>
            <SortableTh label="Ticker" sortKey="ticker" sort={sort} className={pin('pinnedTicker')} />
            <th className={pin('pinnedClass')}>Class</th>
            <th className={styles.num}>Units</th>
            <th className={styles.num}>Last close</th>
            <th className={styles.num} title="Invested: cost of the remaining Lots">Cost</th>
            {th('Value', 'value')}
            {th('Weight', 'weight')}
            {th('Days open', 'daysOpen', 'Weighted Days Open: age of the Lots weighted by cost')}
            {th('Unrealized Gain', 'gain', 'Sorts by the relative gain')}
            <MeasureHeaders sort={sort} className={styles.num} />
            <th title="Baskets you can see that contain this instrument">Baskets</th>
          </tr>
        </thead>
        {assetClasses.map((group) => (
          <tbody key={group.assetClass}>
            {subtotalRow(group)}
            {sorted.filter((row) => row.holding.assetClass === group.assetClass).map(holdingRow)}
          </tbody>
        ))}
      </table>
    </div>
    </>
  )
})
