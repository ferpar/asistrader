import { useCallback, useMemo, type MouseEvent, type ReactNode } from 'react'
import type { BasketKind, BasketStyle, RankingRow } from '../../domain/basket/types'
import { NO_STYLE, NO_STYLE_LABEL, styleTitle } from '../../domain/basket/style'
import { countryName, flagOf, marketDisplay, marketLabel, marketTitle, type Markets } from '../../domain/basket/market'
import { useMultiSort, useSortedRows } from '../../hooks/useMultiSort'
import { SortableTh } from '../../components/table/SortableTh'
import { SortBar } from '../../components/table/SortBar'
import { ShowMore } from '../../components/table/ShowMore'
import { DockToggles, TableToolbar } from '../../components/table/TableToolbar'
import { useTableDocking } from '../../components/table/useTableDocking'
import { MeasureCells, MeasureHeaders } from '../../components/table/MeasureCells'
import { VigorCell, VigorHeader } from '../../components/table/VigorCell'
import { VIGOR_KEY, VIGOR_LABEL, vigorField, vigorScore } from '../../components/table/vigorColumn'
import { isMeasureKey, MEASURE_LABELS, measureValue, type MeasureKey } from '../../components/table/measureColumns'
import { useTopN } from '../../hooks/useTopN'
import { FilterBar } from '../../components/table/FilterBar'
import { measureFields, type ChoiceField } from '../../components/table/rowFilters'
import { useRowFilters, type RowFilterState } from '../../components/table/useRowFilters'
import { TargetPaceCell } from '../../components/table/TargetPaceCell'
import {
  CALENDAR_TARGET_PACE_TITLE,
  TARGET_PACE_KEY,
  TARGET_PACE_LABEL,
  targetPaceChoiceField,
} from '../../components/table/targetPaceColumn'
import { targetPaceSortValue, type TargetPaceOrReason } from '../../domain/targetPace/targetPace'
import { calendarTargetPace } from '../../domain/targetPace/calendarYear'
import { localTodayIso } from '../../utils/dateOnly'
import { BasketInfo, InstrumentInfo } from '../../components/InstrumentInfo'
import styles from './Baskets.module.css'

type RankingKey =
  | 'name'
  | 'kind'
  | 'style'
  | 'market'
  | 'members'
  | typeof TARGET_PACE_KEY
  | typeof VIGOR_KEY
  | MeasureKey

/** Every sortable column's header label, for the sort bar (and the saved order's check). */
const SORT_LABELS: Record<RankingKey, string> = {
  name: 'Basket',
  kind: 'Kind',
  style: 'Style',
  market: 'Market',
  members: 'Members',
  [TARGET_PACE_KEY]: TARGET_PACE_LABEL,
  [VIGOR_KEY]: VIGOR_LABEL,
  ...MEASURE_LABELS,
}
const SORT_PERSIST = { tableKey: 'basketRanking', keys: Object.keys(SORT_LABELS) as RankingKey[] }

const KIND_LABEL: Record<RankingRow['kind'], string> = {
  curated: 'Curated',
  personal: 'Personal',
  benchmark: 'Benchmark',
}

/** A row's Style; benchmarks have none. */
const styleOf = (row: RankingRow): BasketStyle | null => (row.kind === 'benchmark' ? null : row.style)

function value(row: RankingRow, key: Exclude<RankingKey, typeof TARGET_PACE_KEY>): string | number | null {
  if (isMeasureKey(key)) return measureValue(row.indicators, key)
  if (key === VIGOR_KEY) return vigorScore(row.vigor)
  switch (key) {
    case 'name':
      return row.name
    case 'kind':
      return KIND_LABEL[row.kind]
    case 'style':
      return styleOf(row)?.name ?? null
    case 'market':
      return marketLabel(row.markets)
    case 'members':
      return row.memberCount
  }
}

type BasketRow = Extract<RankingRow, { kind: BasketKind }>

/**
 * Filterable on Vigor and the shared measures, and with "is one of" on Kind,
 * Style, Market and the Target Pace state; the search reads the name (and a
 * benchmark's symbol, ISIN and TradingView Code) and the Market, by code or
 * country name.
 */
const FILTER_FIELDS = [vigorField((row: RankingRow) => row.vigor), ...measureFields((row: RankingRow) => row.indicators)]

/**
 * A row matches a Market filter when every one of its known Markets is
 * selected (`matchesChoice`): "Spain" keeps the Spanish Baskets, not mixed
 * ones holding a Spanish name. A benchmark's Market is its own listing's.
 *
 * A row without a Style has the value `NO_STYLE` ("No Style"), so it can be
 * selected like a Style. Style names are read from the rows (the backend
 * owns them), so the fields depend on the rows.
 */
function choiceFields(rows: readonly RankingRow[]): ChoiceField<RankingRow>[] {
  const styleNames = new Map<string, string>()
  for (const row of rows) {
    const style = styleOf(row)
    if (style) styleNames.set(style.key, style.name)
  }
  return [
    {
      key: 'kind',
      label: 'Kind',
      values: (row) => [row.kind],
      labelOf: (kind) => KIND_LABEL[kind as RankingRow['kind']] ?? kind,
    },
    {
      key: 'style',
      label: 'Style',
      values: (row) => [styleOf(row)?.key ?? NO_STYLE],
      labelOf: (key) => (key === NO_STYLE ? NO_STYLE_LABEL : (styleNames.get(key) ?? key)),
    },
    {
      key: 'market',
      label: 'Market',
      values: (row) => row.markets.known.map((m) => m.code),
      labelOf: countryName,
    },
  ]
}
const filterText = (row: RankingRow) => [
  row.name,
  ...(row.kind === 'benchmark' ? [row.id, row.details.isin, row.details.tradingViewCode] : []),
  ...row.markets.known.flatMap((m) => [m.code, countryName(m.code)]),
]

/** Rows shown before "Show all", as on the Trades table. */
export const RANKING_ROW_LIMIT = 25

/** A Market cell: one flag with its code, up to 3 flags, or "Mixed"; the full list on hover. */
function MarketCell({ markets }: { markets: Markets }) {
  const display = marketDisplay(markets)
  const title = marketTitle(markets)
  switch (display.kind) {
    case 'none':
      return (
        <span title={title} className={styles.muted}>
          —
        </span>
      )
    case 'single':
      return (
        <span title={title}>
          {flagOf(display.code)} {display.code}
        </span>
      )
    case 'flags':
      return (
        <span title={title} className={styles.flags}>
          {display.codes.map((code) => (
            <span key={code}>{flagOf(code)}</span>
          ))}
        </span>
      )
    case 'mixed':
      return (
        <span title={title} className={styles.mixed}>
          Mixed
        </span>
      )
  }
}

/** A Style cell: the Style's name, its driver and sensitivities on hover; — without one. */
function StyleCell({ style }: { style: BasketStyle | null }) {
  if (!style) return <span className={styles.muted}>—</span>
  return (
    <span className={styles.style} title={styleTitle(style)}>
      {style.name}
    </span>
  )
}


/**
 * The Basket ranking's filters and the rows they keep, with each row's
 * Target Pace (which the state filter reads and the table shows).
 */
export type BasketRankingFilters = RowFilterState<RankingRow> & {
  /** A row's Target Pace on the calendar year, or why it has none. */
  paceOf: (row: RankingRow) => TargetPaceOrReason
}

const NO_ROW_PACE: TargetPaceOrReason = { pace: null, reason: 'Not measured yet' }

/**
 * Each row's Target Pace on the calendar year against `yearlyTarget`: a
 * Basket on its Basket Index, a Benchmark on its closes. Everything here
 * shares one clock, so the rows compare directly.
 */
function rankingPaces(rows: readonly RankingRow[], yearlyTarget: number): Map<RankingRow, TargetPaceOrReason> {
  const asOf = localTodayIso()
  return new Map(
    rows.map((row) => [
      row,
      row.indicators.error
        ? { pace: null, reason: row.indicators.error }
        : calendarTargetPace(row.indicators.datedCloses, yearlyTarget, asOf),
    ]),
  )
}

/**
 * The Basket ranking's filters (saved as the `basketRanking` table's), held
 * by the page so one filter bar narrows both the table and the BCR chart,
 * and each row's Target Pace against the user's `yearlyTarget`.
 */
export function useBasketRankingFilters(rows: readonly RankingRow[], yearlyTarget: number): BasketRankingFilters {
  const paces = useMemo(() => rankingPaces(rows, yearlyTarget), [rows, yearlyTarget])
  const paceOf = useCallback((row: RankingRow) => paces.get(row) ?? NO_ROW_PACE, [paces])
  const choices = useMemo(
    () => [...choiceFields(rows), targetPaceChoiceField((row: RankingRow) => paceOf(row).pace)],
    [rows, paceOf],
  )
  const state = useRowFilters('basketRanking', rows, FILTER_FIELDS, filterText, choices)
  return { ...state, paceOf }
}

interface BasketRankingTableProps {
  rows: RankingRow[]
  /** The filters, from `useBasketRankingFilters` over the same rows. */
  filter: BasketRankingFilters
  onOpen: (id: number) => void
  /** Per-Basket actions (copy, rename…) in a trailing column; benchmarks get none. */
  renderActions?: (row: BasketRow) => ReactNode
}

/** Clicks inside an element marked with this stay there instead of opening the row. */
const keepClick = (e: MouseEvent) => e.stopPropagation()

/**
 * Baskets and benchmark reference rows measured on their index series, with
 * their Target Pace on the calendar year (from `filter.paceOf`) and their
 * Vigor (breakdown on hover), sorted by Momentum Score by default. Every column sorts; shift-click adds a
 * tie-breaker. The Kind column marks Curated, Personal and benchmark rows;
 * the Style column names a Basket's Style (its driver and sensitivities on
 * hover); the Market column shows where each is listed. A Basket's whole row opens
 * its detail view (its name stays a button for keyboard users); benchmark
 * rows don't react, as there is no benchmark detail view. The ⓘ after a name
 * tells what a Basket or benchmark is (clicking it, or in its popover, never
 * opens the row). The filter bar narrows the rows (measure thresholds, Kind,
 * Style and Market, a search on name, Market, or a benchmark's ISIN or TradingView
 * Code) before they are sorted and capped; the page holds the filters, as
 * the BCR chart follows them too.
 */
export function BasketRankingTable({ rows, filter, onOpen, renderActions }: BasketRankingTableProps) {
  const sort = useMultiSort<RankingKey>([{ key: 'momentum', dir: 'desc' }], SORT_PERSIST)
  const { paceOf } = filter
  const getValue = useCallback(
    (row: RankingRow, key: RankingKey) =>
      key === TARGET_PACE_KEY ? targetPaceSortValue(paceOf(row).pace) : value(row, key),
    [paceOf],
  )
  const docking = useTableDocking('basketRanking')
  const sorted = useSortedRows(filter.matching, sort.terms, getValue)
  const top = useTopN(sorted, RANKING_ROW_LIMIT)
  /** The Basket column stays in view while Dock columns is on. */
  const pinned = docking.columns ? styles.pinned : undefined

  const th = (label: string, key: RankingKey, title?: string, numeric = true, className?: string) => (
    <SortableTh label={label} sortKey={key} numeric={numeric} sort={sort} title={title} className={className} />
  )

  return (
    <>
    <TableToolbar label="Basket ranking options">
      <FilterBar state={filter} total={rows.length} searchLabel="Search name, market or ISIN" />
      <SortBar sort={sort} labels={SORT_LABELS} />
      <DockToggles docking={docking} />
    </TableToolbar>
    <div className={`${styles.tableWrap} ${docking.boxClassName}`}>
      <table className={styles.table}>
        <thead>
          <tr>
            {th('Basket', 'name', undefined, false, pinned)}
            {th('Kind', 'kind', undefined, false)}
            {th('Style', 'style', 'The economic behaviour a Basket bets on', false)}
            {th('Market', 'market', 'The countries where the instruments are listed', false)}
            {th('Members', 'members')}
            {th(TARGET_PACE_LABEL, TARGET_PACE_KEY, CALENDAR_TARGET_PACE_TITLE)}
            <VigorHeader sort={sort} />
            <MeasureHeaders sort={sort} />
            {renderActions && <th aria-label="Actions" />}
            <th aria-hidden="true" />
          </tr>
        </thead>
        <tbody>
          {top.visible.map((row) => {
            const kind = (
              <td>
                <span className={`${styles.badge} ${styles[row.kind]}`}>{KIND_LABEL[row.kind]}</span>
              </td>
            )
            const style = (
              <td>
                <StyleCell style={styleOf(row)} />
              </td>
            )
            const market = (
              <td>
                <MarketCell markets={row.markets} />
              </td>
            )
            const { pace, reason } = paceOf(row)
            const targetPace = (
              <TargetPaceCell pace={pace} emptyTitle={reason ?? ''} className={styles.num} emptyClassName={styles.muted} />
            )
            if (row.kind === 'benchmark') {
              return (
                <tr key={`${row.kind}:${row.id}`} className={styles.inertRow}>
                  <td className={[pinned, styles.referenceName].filter(Boolean).join(' ')}>
                    {row.name}
                    <InstrumentInfo symbol={row.id} name={row.name} details={row.details} />
                  </td>
                  {kind}
                  {style}
                  {market}
                  <td className={styles.num}>—</td>
                  {targetPace}
                  <VigorCell vigor={row.vigor} emptyClassName={styles.muted} />
                  <MeasureCells indicators={row.indicators} />
                  {renderActions && <td className={styles.rowActions} />}
                  <td />
                </tr>
              )
            }
            return (
              <tr key={`${row.kind}:${row.id}`} className={styles.openableRow} onClick={() => onOpen(row.id)}>
                <td className={pinned}>
                  <button
                    type="button"
                    className={styles.linkButton}
                    onClick={(e) => {
                      keepClick(e)
                      onOpen(row.id)
                    }}
                  >
                    {row.name}
                  </button>
                  {/* The popover is portaled, but its clicks still bubble here in React. */}
                  <span onClick={keepClick}>
                    <BasketInfo name={row.name} description={row.description} memberCount={row.memberCount} />
                  </span>
                </td>
                {kind}
                {style}
                {market}
                <td className={styles.num}>{row.memberCount}</td>
                {targetPace}
                <VigorCell vigor={row.vigor} emptyClassName={styles.muted} />
                <MeasureCells indicators={row.indicators} />
                {renderActions && (
                  <td className={styles.rowActions} onClick={keepClick}>
                    {renderActions(row)}
                  </td>
                )}
                <td className={styles.chevron} aria-hidden="true">
                  ›
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
    {top.canExpand && <ShowMore expanded={top.expanded} total={top.total} onToggle={top.toggle} />}
    </>
  )
}
