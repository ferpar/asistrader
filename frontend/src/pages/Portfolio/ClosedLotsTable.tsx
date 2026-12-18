import { useMemo } from 'react'
import { fmtMoney, fmtPct } from '../../components/portfolio/format'
import { signClass } from '../../components/portfolio/signClass'
import { SortableTh } from '../../components/table/SortableTh'
import { SortBar } from '../../components/table/SortBar'
import { DockToggles, TableToolbar, ToolbarToggle } from '../../components/table/TableToolbar'
import { FilterBar } from '../../components/table/FilterBar'
import type { FilterField } from '../../components/table/rowFilters'
import { useRowFilters } from '../../components/table/useRowFilters'
import { useTableDocking } from '../../components/table/useTableDocking'
import { useDockedHeaderHeight } from '../../components/table/useDockedHeaderHeight'
import { useMultiSort, useSortedRows, type Sortable } from '../../hooks/useMultiSort'
import { usePersistedBoolean } from '../../hooks/usePersistedBoolean'
import {
  closedLotTotals,
  groupClosedLotsByTicker,
  type ClosedLotGroup,
  type ClosedLotTotals,
} from '../../domain/portfolio/closedLots'
import type { ClosedLot } from '../../domain/portfolio/types'
import { fmtDate, fmtOptionalPct, fmtPrice, fmtUnits } from './format'
import styles from './Portfolio.module.css'

type SortKey = 'ticker' | 'sold' | 'units' | 'cost' | 'proceeds' | 'gain' | 'gainPct' | 'daysHeld'

const SORT_LABELS: Record<SortKey, string> = {
  ticker: 'Ticker',
  sold: 'Bought → Sold',
  units: 'Units',
  cost: 'Cost',
  proceeds: 'Proceeds',
  gain: 'Realized Gain',
  gainPct: 'Realized Gain %',
  daysHeld: 'Days held',
}
const SORT_PERSIST = { tableKey: 'closedLots', keys: Object.keys(SORT_LABELS) as SortKey[] }

const fmtAmount = (v: number) => v.toLocaleString('en-US', { maximumFractionDigits: 2 })

const FILTER_FIELDS: FilterField<ClosedLot>[] = [
  { key: 'cost', label: 'Cost', value: (lot) => lot.cost.toNumber(), format: fmtAmount },
  { key: 'proceeds', label: 'Proceeds', value: (lot) => lot.proceeds.toNumber(), format: fmtAmount },
  { key: 'gain', label: 'Realized Gain', value: (lot) => lot.realizedGain.toNumber(), format: fmtAmount },
  {
    key: 'gainPct',
    label: 'Realized Gain %',
    value: (lot) => lot.realizedGainPct,
    format: fmtPct,
    percent: true,
  },
  { key: 'daysHeld', label: 'Days held', value: (lot) => lot.daysHeld, format: String },
]

const filterText = (lot: ClosedLot) => [lot.ticker]

function rowValue(lot: ClosedLot, key: SortKey): Sortable {
  switch (key) {
    case 'ticker':
      return lot.ticker
    case 'sold':
      // Sell date, then buy date: ISO dates compare as strings.
      return `${fmtDate(lot.sellDate)} ${fmtDate(lot.buyDate)}`
    case 'units':
      return lot.units.toNumber()
    case 'cost':
      return lot.cost.toNumber()
    case 'proceeds':
      return lot.proceeds.toNumber()
    case 'gain':
      return lot.realizedGain.toNumber()
    case 'gainPct':
      return lot.realizedGainPct
    case 'daysHeld':
      return lot.daysHeld
  }
}

/**
 * Every Closed Lot of the Portfolio (the Lots, or parts of Lots, its Sells
 * consumed), fully sold instruments included. Grouped by instrument unless
 * "Group by instrument" is off (saved per table): each group is headed by its
 * totals, sorted within, and docks under a docked header like the Holdings'
 * Asset Class rows. The footer totals every Closed Lot, so its Realized Gain
 * is the Portfolio's. The filter bar narrows the rows; group and grand totals
 * stay whole, and a group label reads "N of M" while filtering.
 */
export function ClosedLotsTable({
  closedLots,
  currency,
}: {
  /** In replay order: Sell by Sell, oldest Lot first. */
  closedLots: ClosedLot[]
  currency: string
}) {
  const docking = useTableDocking('closedLots')
  const { boxRef, headRef } = useDockedHeaderHeight()
  const filter = useRowFilters('closedLots', closedLots, FILTER_FIELDS, filterText)
  const sort = useMultiSort<SortKey>([], SORT_PERSIST)
  const sorted = useSortedRows(filter.matching, sort.terms, rowValue)
  const groups = useMemo(() => groupClosedLotsByTicker(closedLots), [closedLots])
  const total = useMemo(() => closedLotTotals(closedLots), [closedLots])

  const [grouped, setGrouped] = usePersistedBoolean('table:closedLots:groupByInstrument', true)
  const changeGrouping = (on: boolean) => {
    // Within a group every row has the same ticker: drop it from the sort.
    if (on) sort.remove('ticker')
    setGrouped(on)
  }

  const pin = (column: 'pinnedTicker' | 'pinnedClass' | 'pinnedGroup') =>
    docking.columns ? `${styles.pinned} ${styles[column]}` : ''

  const th = (key: SortKey, title?: string) => (
    <SortableTh label={SORT_LABELS[key]} sortKey={key} sort={sort} numeric className={styles.num} title={title} />
  )

  /** Cost, proceeds and Realized Gain (absolute and relative) of a set of Closed Lots. */
  const moneyCells = (t: Pick<ClosedLotTotals, 'cost' | 'proceeds' | 'realizedGain' | 'realizedGainPct'>) => {
    const gain = t.realizedGain.toNumber()
    return (
      <>
        <td className={styles.num}>{fmtMoney(t.cost.toNumber(), currency)}</td>
        <td className={styles.num}>{fmtMoney(t.proceeds.toNumber(), currency)}</td>
        <td className={`${styles.num} ${signClass(gain)}`}>{fmtMoney(gain, currency)}</td>
        <td className={`${styles.num} ${signClass(gain)}`}>{fmtOptionalPct(t.realizedGainPct)}</td>
      </>
    )
  }

  const lotRow = (lot: ClosedLot, index: number) => (
    <tr key={index} data-closed-lot={`${lot.ticker} ${fmtDate(lot.buyDate)}→${fmtDate(lot.sellDate)}`}>
      <td className={pin('pinnedTicker')}>
        <strong>{lot.ticker}</strong>
      </td>
      <td className={pin('pinnedClass')}>
        {fmtDate(lot.buyDate)} → {fmtDate(lot.sellDate)}
      </td>
      <td className={styles.num}>{fmtUnits(lot.units)}</td>
      <td className={styles.num}>
        {fmtPrice(lot.buyPrice)} <span className={styles.muted}>{lot.currency}</span>
      </td>
      <td className={styles.num}>
        {fmtPrice(lot.sellPrice)} <span className={styles.muted}>{lot.currency}</span>
      </td>
      {moneyCells(lot)}
      <td className={styles.num}>{lot.daysHeld}</td>
    </tr>
  )

  /** `shown`: the group's Closed Lots matching the filters, counted in its label while filtering. */
  const groupRow = (group: ClosedLotGroup, shown: number) => (
    <tr className={`${styles.subtotal} ${docking.header ? styles.dockedGroup : ''}`}>
      <td colSpan={2} className={pin('pinnedGroup')}>
        <span className={styles.groupLabel}>{group.ticker}</span>{' '}
        <span className={styles.muted}>
          · {filter.active && `${shown} of `}
          {group.totals.count} {group.totals.count === 1 ? 'Closed Lot' : 'Closed Lots'}
        </span>
      </td>
      <td className={styles.num}>{fmtUnits(group.totals.units)}</td>
      <td colSpan={2} />
      {moneyCells(group.totals)}
      <td />
    </tr>
  )

  // Each row is keyed by its place in the replay, stable across sorts and groupings.
  const indexOf = new Map(closedLots.map((lot, i) => [lot, i]))
  const rowsOf = (lots: ClosedLot[]) => lots.map((lot) => lotRow(lot, indexOf.get(lot) ?? 0))

  return (
    <>
      <TableToolbar label="Closed Lots table options">
        <FilterBar state={filter} total={closedLots.length} />
        <SortBar sort={sort} labels={SORT_LABELS} />
        <ToolbarToggle
          label="Group by instrument"
          checked={grouped}
          onChange={changeGrouping}
          title="Group the Closed Lots by instrument under total rows; off, they form one list and Ticker sorts"
        />
        <DockToggles docking={docking} />
      </TableToolbar>
      <div ref={boxRef} className={`${styles.tableWrap} ${docking.boxClassName}`}>
        <table className={styles.table}>
          <thead ref={headRef}>
            <tr>
              {grouped ? (
                <th className={pin('pinnedTicker')}>Ticker</th>
              ) : (
                <SortableTh label="Ticker" sortKey="ticker" sort={sort} className={pin('pinnedTicker')} />
              )}
              <SortableTh
                label={SORT_LABELS.sold}
                sortKey="sold"
                sort={sort}
                className={pin('pinnedClass')}
                title="Buy date of the Lot and date of the Sell that consumed it; sorts by the Sell"
              />
              {th('units', 'Units consumed, split-adjusted')}
              <th className={styles.num} title="Split-adjusted, in the instrument's currency">Buy price</th>
              <th className={styles.num} title="Split-adjusted, in the instrument's currency">Sell price</th>
              {th('cost', 'Cost of the units consumed, fees included')}
              {th('proceeds', "This Lot's share of the Sell's proceeds net of fees")}
              {th('gain', 'Proceeds minus cost')}
              {th('gainPct', 'Realized Gain relative to cost')}
              {th('daysHeld', 'Calendar days from the Buy to the Sell')}
            </tr>
          </thead>
          {grouped ? (
            groups.map((group) => {
              const groupRows = sorted.filter((lot) => lot.ticker === group.ticker)
              if (filter.active && groupRows.length === 0) return null
              return (
                <tbody key={group.ticker}>
                  {groupRow(group, groupRows.length)}
                  {rowsOf(groupRows)}
                </tbody>
              )
            })
          ) : (
            <tbody>{rowsOf(sorted)}</tbody>
          )}
          <tfoot>
            <tr className={styles.closedLotsTotal}>
              <td colSpan={2} className={pin('pinnedGroup')}>
                All Closed Lots <span className={styles.muted}>· {total.count}</span>
              </td>
              <td colSpan={3} />
              {moneyCells(total)}
              <td />
            </tr>
          </tfoot>
        </table>
      </div>
    </>
  )
}
