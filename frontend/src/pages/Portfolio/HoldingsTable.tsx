import { Fragment, useEffect, useMemo, useRef, useState } from 'react'
import { observer } from '@legendapp/state/react'
import {
  useConvictionStore,
  useIndicatorStore,
  useTickerStore,
  useVigorStore,
} from '../../container/ContainerContext'
import { INSTRUMENT_SEARCH_LABEL, InstrumentInfo } from '../../components/InstrumentInfo'
import { fmtMoney, fmtPct, fmtXirr } from '../../components/portfolio/format'
import { signClass } from '../../components/portfolio/signClass'
import { SortableTh } from '../../components/table/SortableTh'
import { SortBar } from '../../components/table/SortBar'
import { DockToggles, TableToolbar, ToolbarToggle } from '../../components/table/TableToolbar'
import { useTableDocking } from '../../components/table/useTableDocking'
import { useDockedHeaderHeight } from '../../components/table/useDockedHeaderHeight'
import { FilterBar } from '../../components/table/FilterBar'
import { measureFields, type ChoiceField, type FilterField } from '../../components/table/rowFilters'
import { useRowFilters } from '../../components/table/useRowFilters'
import { MeasureCells, MeasureHeaders } from '../../components/table/MeasureCells'
import { VigorCell, VigorHeader } from '../../components/table/VigorCell'
import { VIGOR_KEY, VIGOR_LABEL, vigorField, vigorScore } from '../../components/table/vigorColumn'
import { ConvictionCell } from '../../components/table/ConvictionCell'
import { GradeCell } from '../../components/table/GradeCell'
import { GradeHeader, type GradeSetting } from '../../components/table/GradeHeader'
import { GRADE_KEY, GRADE_LABEL, gradeChoiceField, type GradeLabels } from '../../components/table/gradeColumn'
import { gradeCounts, gradeOf, gradeSortValue, resolveVigorThreshold } from '../../domain/grade/grade'
import { DEFAULT_VIGOR_THRESHOLD, type Grade } from '../../domain/grade/types'
import { TargetPaceCell } from '../../components/table/TargetPaceCell'
import {
  TARGET_PACE_KEY,
  TARGET_PACE_LABEL,
  TARGET_PACE_TITLE,
  targetPaceChoiceField,
} from '../../components/table/targetPaceColumn'
import { ExchangeCell, MarketCell } from '../../components/table/ListingCells'
import {
  EXCHANGE_LABEL,
  EXCHANGE_TITLE,
  exchangeField,
  exchangeValue,
  MARKET_LABEL,
  MARKET_TITLE,
  marketField,
  marketValue,
} from '../../components/table/listingColumns'
import {
  CONVICTION_LABEL,
  CONVICTION_TITLE,
  convictionField,
} from '../../components/table/convictionColumn'
import {
  isMeasureKey,
  measureValue,
  MEASURE_COLUMNS,
  MEASURE_LABELS,
  type MeasureKey,
} from '../../components/table/measureColumns'
import { useMultiSort, useSortedRows, type Sortable } from '../../hooks/useMultiSort'
import { usePersistedBoolean } from '../../hooks/usePersistedBoolean'
import {
  ASSET_CLASS_LABELS,
  type AssetClass,
  type AssetClassChoice,
  type AssetClassSubtotal,
  type Holding,
  type Lot,
} from '../../domain/portfolio/types'
import type { TickerIndicators } from '../../domain/radar/types'
import type { ConvictionValue } from '../../domain/conviction/types'
import type { Vigor } from '../../domain/vigor/types'
import type { Ticker } from '../../domain/ticker/types'
import { detailsOf, identifiersOf } from '../../domain/ticker/instrumentDetails'
import { targetPaceSortValue, type TargetPace } from '../../domain/targetPace/targetPace'
import { holdingTargetPace } from '../../domain/targetPace/holdingYear'
import { isCloseStale } from '../../domain/shared/staleClose'
import { formatDayMonth, localTodayIso } from '../../utils/dateOnly'
import { fmtDate, fmtOptionalPct, fmtPrice, fmtUnits } from './format'
import { GradeMap } from './GradeMap'
import { HoldingBasketLinks } from './HoldingBasketLinks'
import styles from './Portfolio.module.css'

type SortKey =
  | 'ticker'
  | 'assetClass'
  | 'exchange'
  | 'market'
  | 'value'
  | 'weight'
  | 'daysOpen'
  | 'gain'
  | 'xirr'
  | typeof TARGET_PACE_KEY
  | 'conviction'
  | typeof VIGOR_KEY
  | typeof GRADE_KEY
  | MeasureKey

/** Every sortable column's header label, for the sort bar (and the saved order's check). */
const SORT_LABELS: Record<SortKey, string> = {
  ticker: 'Ticker',
  assetClass: 'Class',
  exchange: EXCHANGE_LABEL,
  market: MARKET_LABEL,
  value: 'Value',
  weight: 'Weight',
  daysOpen: 'Days open',
  gain: 'Unrealized Gain',
  xirr: 'XIRR',
  [TARGET_PACE_KEY]: TARGET_PACE_LABEL,
  conviction: CONVICTION_LABEL,
  [VIGOR_KEY]: VIGOR_LABEL,
  [GRADE_KEY]: GRADE_LABEL,
  ...MEASURE_LABELS,
}
const SORT_PERSIST = { tableKey: 'holdings', keys: Object.keys(SORT_LABELS) as SortKey[] }

/** Why a Holding's measures may be empty: still loading, or no indicator set for its ticker. */
type MeasureStatus = 'ready' | 'loading' | 'missing'

interface Row {
  holding: Holding
  /** The ticker's indicator set; undefined while it hasn't been measured. */
  indicators: TickerIndicators | undefined
  /** The ticker's Vigor; undefined while it hasn't been scored. */
  vigor: Vigor | undefined
  status: MeasureStatus
  /** The user's Conviction about the ticker; null when none. */
  conviction: ConvictionValue | null
  /** The ticker's facts (ISIN, TradingView Code, ...); undefined while not loaded. */
  ticker: Ticker | undefined
  /** Its Target Pace against the user's Yearly Target; null while unmeasured or when it can't be told. */
  pace: TargetPace | null
  /** Why `pace` is null once measured. */
  paceReason: string | null
  /** Its Grade from its Unrealized Gain, Vigor and Conviction. */
  grade: Grade
}

/** A Holding's Grade reads its relative Unrealized Gain. */
const GRADE_LABELS: GradeLabels = { returnLabel: 'Unrealized Gain', averageOf: 'Holdings’' }

const OVERRIDE_CHOICES: AssetClassChoice[] = ['domestic_stock', 'international_stock', 'etf']

/** How long a Holding picked on the Grade Map stays highlighted in the table. */
const HIGHLIGHT_MS = 4000

const fmtDays = (v: number | null) => (v === null ? '—' : v.toFixed(0))

/**
 * Filterable on the Holding's own numeric columns (labelled as in the header;
 * the gain by its relative figure) and on the shared measures.
 */
const FILTER_FIELDS: FilterField<Row>[] = [
  {
    key: 'value',
    label: 'Value',
    value: (row) => row.holding.value.toNumber(),
    format: (v) => v.toLocaleString('en-US', { maximumFractionDigits: 2 }),
  },
  { key: 'weight', label: 'Weight', value: (row) => row.holding.weight, format: fmtPct, percent: true },
  {
    key: 'daysOpen',
    label: 'Days open',
    value: (row) => row.holding.weightedDaysOpen,
    format: (v) => String(Number(v.toFixed(2))),
  },
  {
    key: 'gain',
    label: 'Unrealized Gain %',
    value: (row) => row.holding.unrealizedGainPct,
    format: fmtPct,
    percent: true,
  },
  { key: 'xirr', label: 'XIRR', value: (row) => row.holding.xirr, format: fmtPct, percent: true },
  convictionField((row: Row) => row.conviction),
  vigorField((row: Row) => row.vigor),
  ...measureFields((row: Row) => row.indicators),
]

/**
 * "Is one of" on Asset Class, Exchange, Market and the Target Pace state. A
 * Holding whose Exchange or Market isn't known never matches those (its
 * ticker's facts lack them).
 */
const CHOICE_FIELDS: ChoiceField<Row>[] = [
  {
    key: 'assetClass',
    label: 'Asset Class',
    values: (row) => [row.holding.assetClass],
    labelOf: (assetClass) => ASSET_CLASS_LABELS[assetClass as AssetClass] ?? assetClass,
  },
  exchangeField((row: Row) => row.ticker),
  marketField((row: Row) => row.ticker),
  targetPaceChoiceField((row: Row) => row.pace),
  gradeChoiceField((row: Row) => row.grade),
]

/** The search reads the ticker, name, ISIN and TradingView Code. */
const filterText = (row: Row) => [row.holding.ticker, row.holding.name, ...identifiersOf(row.ticker)]

function rowValue(row: Row, key: SortKey): Sortable {
  if (isMeasureKey(key)) return measureValue(row.indicators, key)
  if (key === VIGOR_KEY) return vigorScore(row.vigor)
  if (key === GRADE_KEY) return gradeSortValue(row.grade)
  switch (key) {
    case 'ticker':
      return row.holding.ticker
    case 'assetClass':
      return ASSET_CLASS_LABELS[row.holding.assetClass]
    case 'exchange':
      return exchangeValue(row.ticker)
    case 'market':
      return marketValue(row.ticker)
    case 'value':
      return row.holding.value.toNumber()
    case 'weight':
      return row.holding.weight
    case 'daysOpen':
      return row.holding.weightedDaysOpen
    case 'gain':
      return row.holding.unrealizedGainPct
    case 'xirr':
      return row.holding.xirr
    case TARGET_PACE_KEY:
      return targetPaceSortValue(row.pace)
    case 'conviction':
      return row.conviction
  }
}

function emptyTitle(row: Row): string {
  if (row.status === 'loading') return 'Measuring…'
  if (row.status === 'missing') return 'Not measured yet: no market data loaded for this ticker'
  return row.indicators?.error ?? 'Not enough price history'
}

function paceTitle(row: Row): string {
  if (row.status !== 'ready') return emptyTitle(row)
  return row.indicators?.error ?? row.paceReason ?? 'Not enough price history'
}

/**
 * Holdings, grouped by Asset Class unless "Group by Asset Class" is off (saved
 * per table). Grouped, each group is headed by a subtotal row (count, Invested,
 * Portfolio Value, weight, Weighted Days Open, Unrealized Gain) set apart as a
 * section header, which docks under a docked header while its group is on
 * screen; every column sorts within its group. Ungrouped, the Holdings form
 * one list sorted as a whole, and the Class column sorts too (by label).
 * Per ticker: cost/value figures, XIRR, its Target Pace against the user's
 * Yearly Target (domain/targetPace: the year runs from the Holding's
 * cost-weighted open date at its average cost and re-anchors on each
 * anniversary; sorted by days ahead, filtered "is one of" on its state),
 * the user's Conviction (edited inline,
 * shared with Basket members), its Vigor (from the VigorStore, breakdown on
 * hover), its Grade (domain/grade: Unrealized Gain, Vigor and Conviction
 * against the Portfolio's Vigor Threshold, averaged over every Holding when
 * so set; breakdown on hover, rule, threshold and counts on the header's ⚙)
 * plus the shared measure columns (as on the Basket tables) from the
 * IndicatorStore (same values as the radar card).
 * Shift-click adds a tie-breaker. The Class column overrides a ticker's Asset
 * Class (global, as tickers are). Exchange and Market, after the pinned
 * Ticker and Class, tell where the instrument is listed (from its ticker's
 * facts).
 * A Holding with two or more Lots expands into one sub-row per Lot, in the
 * Holding's columns (Last close showing the Lot's buy price instead).
 * The filter bar (thresholds, and "is one of" on Asset Class, Exchange and
 * Market) narrows the Holdings within each group (a group with none left is
 * hidden); the subtotals stay whole-group Portfolio figures, and the group
 * label reads "N of M Holdings" while filtering.
 * The Grade Map above the table shows the same Holdings, filters included;
 * picking one there scrolls to its row and highlights it for a moment.
 */
export const HoldingsTable = observer(function HoldingsTable({
  holdings,
  assetClasses,
  currency,
  yearlyTarget,
  onOverride,
  gradeSetting,
}: {
  holdings: Holding[]
  assetClasses: AssetClassSubtotal[]
  currency: string
  /** The user's Yearly Target (0.3 = 30%), which Target Pace measures against. */
  yearlyTarget: number
  /** Set (or clear, with null) a ticker's Asset Class override. */
  onOverride: (symbol: string, assetClass: AssetClassChoice | null) => Promise<void>
  /** The Portfolio's Vigor Threshold for the Grades, and how to change it; 50 ± 0, fixed, without. */
  gradeSetting?: GradeSetting
}) {
  const indicatorStore = useIndicatorStore()
  const indicators = indicatorStore.indicators$.get()
  const loading = indicatorStore.loading$.get()
  const convictionStore = useConvictionStore()
  const convictions = convictionStore.bySymbol$.get()
  const convictionsLoading = convictionStore.loading$.get()
  const vigorStore = useVigorStore()
  const vigor = vigorStore.vigor$.get()
  const vigorLoading = vigorStore.loading$.get()
  const tickers = useTickerStore().tickers$.get()
  const [saving, setSaving] = useState<string | null>(null)
  const docking = useTableDocking('holdings')
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(new Set())
  const toggleLots = (symbol: string) =>
    setExpanded((prev) => {
      const next = new Set(prev)
      if (next.has(symbol)) next.delete(symbol)
      else next.add(symbol)
      return next
    })
  /** Pinned-column classes for the Ticker and Class columns while Dock columns is on. */
  const pin = (column: 'pinnedTicker' | 'pinnedClass' | 'pinnedGroup') =>
    docking.columns ? `${styles.pinned} ${styles[column]}` : ''

  // The threshold's average is over every current Holding, whatever the filters show.
  const thresholdSetting = gradeSetting?.threshold ?? DEFAULT_VIGOR_THRESHOLD
  const threshold = useMemo(
    () => resolveVigorThreshold(thresholdSetting, holdings.map((h) => vigorScore(vigor[h.ticker.toUpperCase()]))),
    [thresholdSetting, holdings, vigor],
  )

  const rows = useMemo<Row[]>(() => {
    const bySymbol = new Map(indicators.map((ind) => [ind.symbol.toUpperCase(), ind]))
    const tickerBySymbol = new Map(tickers.map((t) => [t.symbol.toUpperCase(), t]))
    const asOf = localTodayIso()
    return holdings.map((holding) => {
      const ind = bySymbol.get(holding.ticker.toUpperCase())
      const target = ind ? holdingTargetPace(holding.lots, ind.datedCloses, yearlyTarget, asOf) : null
      const rowVigor = vigor[holding.ticker.toUpperCase()]
      const conviction = convictions[holding.ticker.toUpperCase()]?.value ?? null
      return {
        holding,
        indicators: ind,
        vigor: rowVigor,
        status: ind ? 'ready' : loading ? 'loading' : 'missing',
        conviction,
        ticker: tickerBySymbol.get(holding.ticker.toUpperCase()),
        pace: target?.pace ?? null,
        paceReason: target?.reason ?? null,
        grade: gradeOf(
          { return: holding.unrealizedGainPct, vigor: vigorScore(rowVigor), conviction },
          threshold,
        ),
      }
    })
  }, [holdings, indicators, loading, convictions, vigor, tickers, yearlyTarget, threshold])
  const counts = useMemo(() => gradeCounts(rows.map((row) => row.grade)), [rows])

  const filter = useRowFilters('holdings', rows, FILTER_FIELDS, filterText, CHOICE_FIELDS)
  const sort = useMultiSort<SortKey>([], SORT_PERSIST)
  const sorted = useSortedRows(filter.matching, sort.terms, rowValue)

  const [grouped, setGrouped] = usePersistedBoolean('table:holdings:groupByAssetClass', true)
  const changeGrouping = (on: boolean) => {
    // Within a group every Holding has the same Asset Class, and the Class
    // header stops sorting: drop it from the sort rather than leave it hidden.
    if (on) sort.remove('assetClass')
    setGrouped(on)
  }

  // Docked group rows stick just under the docked header.
  const { boxRef, headRef } = useDockedHeaderHeight()

  const rowRefs = useRef(new Map<string, HTMLTableRowElement>())
  // An object, so picking the same Holding again restarts its highlight.
  const [picked, setPicked] = useState<{ ticker: string } | null>(null)
  useEffect(() => {
    if (!picked) return
    const timer = setTimeout(() => setPicked(null), HIGHLIGHT_MS)
    return () => clearTimeout(timer)
  }, [picked])
  const pickHolding = (ticker: string) => {
    setPicked({ ticker })
    rowRefs.current.get(ticker)?.scrollIntoView?.({ behavior: 'smooth', block: 'center', inline: 'nearest' })
  }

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
    const expandable = h.lots.length >= 2
    const open = expandable && expanded.has(h.ticker)
    return (
      <Fragment key={h.ticker}>
      <tr
        ref={(el) => {
          if (el) rowRefs.current.set(h.ticker, el)
          else rowRefs.current.delete(h.ticker)
        }}
        className={picked?.ticker === h.ticker ? styles.pickedRow : undefined}
      >
        <td className={pin('pinnedTicker')}>
          {expandable && (
            <button
              type="button"
              className={styles.lotToggle}
              aria-expanded={open}
              aria-label={`${open ? 'Hide' : 'Show'} the ${h.lots.length} Lots of ${h.ticker}`}
              onClick={() => toggleLots(h.ticker)}
            >
              {open ? '▾' : '▸'}
            </button>
          )}
          <strong>{h.ticker}</strong>
          <InstrumentInfo symbol={h.ticker} name={h.name} details={detailsOf(row.ticker)} />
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
        <ExchangeCell ticker={row.ticker} emptyClassName={styles.muted} />
        <MarketCell ticker={row.ticker} emptyClassName={styles.muted} />
        <td className={styles.num}>{fmtUnits(h.units)}</td>
        <td className={styles.num}>
          {fmtPrice(h.lastPrice)} <span className={styles.muted}>{h.currency}</span>
          <PriceDate date={h.lastPriceDate} />
        </td>
        <td className={styles.num}>{fmtMoney(h.cost.toNumber(), currency)}</td>
        <td className={styles.num}>{fmtMoney(h.value.toNumber(), currency)}</td>
        <td className={styles.num}>{fmtOptionalPct(h.weight)}</td>
        <td className={styles.num}>{fmtDays(h.weightedDaysOpen)}</td>
        <td className={`${styles.num} ${signClass(gain)}`}>
          {fmtMoney(gain, currency)} <small>({fmtOptionalPct(h.unrealizedGainPct)})</small>
        </td>
        <td className={`${styles.num} ${signClass(h.xirr ?? 0)}`}>{fmtXirr(h.xirr)}</td>
        <TargetPaceCell
          pace={row.pace}
          loading={row.status === 'loading'}
          emptyTitle={paceTitle(row)}
          className={styles.num}
          emptyClassName={styles.muted}
        />
        <ConvictionCell symbol={h.ticker} className={styles.num} />
        <VigorCell
          vigor={row.vigor}
          className={styles.num}
          emptyClassName={styles.muted}
          loading={vigorLoading || loading}
        />
        <GradeCell grade={row.grade} labels={GRADE_LABELS} loading={vigorLoading || convictionsLoading} />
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
      {open && h.lots.map((lot, i) => lotRow(h, lot, i))}
      </Fragment>
    )
  }

  /** One remaining Lot beneath its Holding, in the Holding's columns. */
  const lotRow = (h: Holding, lot: Lot, index: number) => {
    const gain = lot.unrealizedGain.toNumber()
    return (
      <tr key={index} className={styles.lotRow}>
        <td className={`${styles.lotLabel} ${pin('pinnedTicker')}`}>Lot {fmtDate(lot.date)}</td>
        <td className={pin('pinnedClass')} />
        {/* Exchange and Market are the Holding's. */}
        <td colSpan={2} />
        <td className={styles.num}>{fmtUnits(lot.units)}</td>
        <td className={styles.num} title="Buy price">
          {fmtPrice(lot.buyPrice)} <span className={styles.muted}>{h.currency}</span>
        </td>
        <td className={styles.num}>{fmtMoney(lot.cost.toNumber(), currency)}</td>
        <td className={styles.num}>{fmtMoney(lot.value.toNumber(), currency)}</td>
        <td />
        <td className={styles.num}>{fmtDays(lot.daysOpen)}</td>
        <td className={`${styles.num} ${signClass(gain)}`}>
          {fmtMoney(gain, currency)} <small>({fmtOptionalPct(lot.unrealizedGainPct)})</small>
        </td>
        <td className={`${styles.num} ${signClass(lot.xirr ?? 0)}`}>{fmtXirr(lot.xirr)}</td>
        {/* Target Pace, the Conviction, Vigor, Grade, the radar measures and the Baskets column are the Holding's. */}
        <td colSpan={MEASURE_COLUMNS.length + 5} />
      </tr>
    )
  }

  /** `shown`: the group's Holdings matching the filters, counted in its label while filtering. */
  const subtotalRow = (group: AssetClassSubtotal, shown: number) => {
    const gain = group.unrealizedGain.toNumber()
    return (
      <tr className={`${styles.subtotal} ${docking.header ? styles.dockedGroup : ''}`}>
        {/* The label spans the two pinned columns, so it stays in view too. */}
        <td colSpan={2} className={pin('pinnedGroup')}>
          <span className={styles.groupLabel}>{ASSET_CLASS_LABELS[group.assetClass]}</span>{' '}
          <span className={styles.muted}>
            · {filter.active && `${shown} of `}
            {group.count} {group.count === 1 ? 'Holding' : 'Holdings'}
          </span>
        </td>
        {/* Exchange, Market, Units and Last close stay blank. */}
        <td colSpan={4} />
        <td className={styles.num}>{fmtMoney(group.invested.toNumber(), currency)}</td>
        <td className={styles.num}>{fmtMoney(group.portfolioValue.toNumber(), currency)}</td>
        <td className={styles.num}>{fmtOptionalPct(group.weight)}</td>
        <td className={styles.num}>{fmtDays(group.weightedDaysOpen)}</td>
        <td className={`${styles.num} ${signClass(gain)}`}>
          {fmtMoney(gain, currency)} <small>({fmtOptionalPct(group.unrealizedGainPct)})</small>
        </td>
        {/* XIRR, Target Pace, Conviction, Vigor, Grade, the measures and the Baskets column stay blank. */}
        <td colSpan={MEASURE_COLUMNS.length + 6} />
      </tr>
    )
  }

  return (
    <>
    <GradeMap
      rows={filter.matching}
      allRows={rows}
      threshold={threshold}
      labels={GRADE_LABELS}
      loading={loading || vigorLoading || convictionsLoading}
      measureGap={emptyTitle}
      onSelect={pickHolding}
    />
    <TableToolbar label="Holdings table options">
      <FilterBar state={filter} total={rows.length} searchLabel={INSTRUMENT_SEARCH_LABEL} />
      <SortBar sort={sort} labels={SORT_LABELS} />
      <ToolbarToggle
        label="Group by Asset Class"
        checked={grouped}
        onChange={changeGrouping}
        title="Group the Holdings by Asset Class under subtotal rows; off, they form one list and Class sorts"
      />
      <DockToggles docking={docking} />
    </TableToolbar>
    <div ref={boxRef} className={`${styles.tableWrap} ${docking.boxClassName}`}>
      <table className={styles.table}>
        <thead ref={headRef}>
          <tr>
            <SortableTh label="Ticker" sortKey="ticker" sort={sort} className={pin('pinnedTicker')} />
            {grouped ? (
              <th className={pin('pinnedClass')}>Class</th>
            ) : (
              <SortableTh
                label="Class"
                sortKey="assetClass"
                sort={sort}
                className={pin('pinnedClass')}
                title="Sorts by Asset Class"
              />
            )}
            <SortableTh label={EXCHANGE_LABEL} sortKey="exchange" sort={sort} title={EXCHANGE_TITLE} />
            <SortableTh label={MARKET_LABEL} sortKey="market" sort={sort} title={MARKET_TITLE} />
            <th className={styles.num}>Units</th>
            <th className={styles.num}>Last close</th>
            <th className={styles.num} title="Invested: cost of the remaining Lots">Cost</th>
            {th('Value', 'value')}
            {th('Weight', 'weight')}
            {th('Days open', 'daysOpen', 'Weighted Days Open: age of the Lots weighted by cost')}
            {th('Unrealized Gain', 'gain', 'Sorts by the relative gain')}
            {th(
              'XIRR',
              'xirr',
              'Annualised return of the Buys, Sells and today\'s value (a Lot: of its cost to today\'s value); — under 30 days old',
            )}
            {th(TARGET_PACE_LABEL, TARGET_PACE_KEY, TARGET_PACE_TITLE)}
            {th(CONVICTION_LABEL, 'conviction', CONVICTION_TITLE)}
            <VigorHeader sort={sort} className={styles.num} />
            <GradeHeader sort={sort} threshold={threshold} counts={counts} labels={GRADE_LABELS} setting={gradeSetting} />
            <MeasureHeaders sort={sort} className={styles.num} />
            <th title="Baskets you can see that contain this instrument">Baskets</th>
          </tr>
        </thead>
        {grouped ? (
          assetClasses.map((group) => {
            const groupRows = sorted.filter((row) => row.holding.assetClass === group.assetClass)
            // A group with no Holdings matching the filters is hidden.
            if (filter.active && groupRows.length === 0) return null
            return (
              <tbody key={group.assetClass}>
                {subtotalRow(group, groupRows.length)}
                {groupRows.map(holdingRow)}
              </tbody>
            )
          })
        ) : (
          <tbody>{sorted.map(holdingRow)}</tbody>
        )}
      </table>
    </div>
    </>
  )
})

/** The date of the price a Holding is valued at (its Last Close, or its latest
 *  Transaction's price without one), highlighted when it's stale. */
function PriceDate({ date }: { date: Date }) {
  const stale = isCloseStale(date, new Date())
  return (
    <small
      className={`${styles.priceDate} ${stale ? styles.staleDate : ''}`}
      title={
        stale
          ? `Stale: no newer price stored since ${fmtDate(date)}`
          : `Priced as of ${fmtDate(date)}`
      }
      data-stale={stale || undefined}
    >
      {formatDayMonth(date)}
    </small>
  )
}
