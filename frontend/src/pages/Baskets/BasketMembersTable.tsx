import { useMemo } from 'react'
import { observer } from '@legendapp/state/react'
import {
  useConvictionStore,
  useIndicatorStore,
  useTickerStore,
  useVigorStore,
} from '../../container/ContainerContext'
import { INSTRUMENT_SEARCH_LABEL, InstrumentInfo } from '../../components/InstrumentInfo'
import type { Ticker } from '../../domain/ticker/types'
import { detailsOf, identifiersOf } from '../../domain/ticker/instrumentDetails'
import type { BasketMember } from '../../domain/basket/types'
import type { TickerIndicators } from '../../domain/radar/types'
import type { ConvictionValue } from '../../domain/conviction/types'
import type { Vigor } from '../../domain/vigor/types'
import { useMultiSort, useSortedRows, type Sortable } from '../../hooks/useMultiSort'
import { SortableTh } from '../../components/table/SortableTh'
import { SortBar } from '../../components/table/SortBar'
import { ShowMore } from '../../components/table/ShowMore'
import { DockToggles, TableToolbar } from '../../components/table/TableToolbar'
import { useTableDocking } from '../../components/table/useTableDocking'
import { useTopN } from '../../hooks/useTopN'
import { FilterBar } from '../../components/table/FilterBar'
import { measureFields } from '../../components/table/rowFilters'
import { useRowFilters } from '../../components/table/useRowFilters'
import { MeasureCells, MeasureHeaders } from '../../components/table/MeasureCells'
import { VigorCell, VigorHeader } from '../../components/table/VigorCell'
import { VIGOR_KEY, VIGOR_LABEL, vigorField, vigorScore } from '../../components/table/vigorColumn'
import { ConvictionCell } from '../../components/table/ConvictionCell'
import { GradeCell, type GradeLabels } from '../../components/table/GradeCell'
import { GradeHeader, type GradeSetting } from '../../components/table/GradeHeader'
import { GRADE_KEY, GRADE_LABEL, gradeChoiceField } from '../../components/table/gradeColumn'
import { gradeCounts, gradeOf, gradeSortValue, resolveVigorThreshold } from '../../domain/grade/grade'
import { DEFAULT_VIGOR_THRESHOLD, type Grade } from '../../domain/grade/types'
import { TargetPaceCell } from '../../components/table/TargetPaceCell'
import {
  CALENDAR_TARGET_PACE_TITLE,
  TARGET_PACE_KEY,
  TARGET_PACE_LABEL,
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
import { isMeasureKey, MEASURE_LABELS, measureValue, type MeasureKey } from '../../components/table/measureColumns'
import { targetPaceSortValue, type TargetPace } from '../../domain/targetPace/targetPace'
import { calendarTargetPace } from '../../domain/targetPace/calendarYear'
import { localTodayIso } from '../../utils/dateOnly'
import styles from './Baskets.module.css'
import detail from './BasketDetail.module.css'

type MemberKey =
  | 'symbol'
  | 'exchange'
  | 'market'
  | 'held'
  | typeof TARGET_PACE_KEY
  | 'conviction'
  | typeof VIGOR_KEY
  | typeof GRADE_KEY
  | MeasureKey

/** Every sortable column's header label, for the sort bar (and the saved order's check). */
const SORT_LABELS: Record<MemberKey, string> = {
  symbol: 'Ticker',
  exchange: EXCHANGE_LABEL,
  market: MARKET_LABEL,
  held: 'Held in',
  [TARGET_PACE_KEY]: TARGET_PACE_LABEL,
  conviction: CONVICTION_LABEL,
  [VIGOR_KEY]: VIGOR_LABEL,
  [GRADE_KEY]: GRADE_LABEL,
  ...MEASURE_LABELS,
}
const SORT_PERSIST = { tableKey: 'basketMembers', keys: Object.keys(SORT_LABELS) as MemberKey[] }

/** Why a member's measures may be empty: still loading, or no indicator set for its ticker. */
type MeasureStatus = 'ready' | 'loading' | 'missing'

/** Rows shown before "Show all", as on the Drivers tables. */
export const MEMBER_ROW_LIMIT = 12

interface Row {
  member: BasketMember
  indicators: TickerIndicators | undefined
  vigor: Vigor | undefined
  status: MeasureStatus
  /** The user's Conviction about the member; null when none. */
  conviction: ConvictionValue | null
  /** The member's facts (ISIN, TradingView Code, ...); undefined while not loaded. */
  ticker: Ticker | undefined
  /** Its Target Pace on the calendar year against the user's Yearly Target; null while unmeasured or when it can't be told. */
  pace: TargetPace | null
  /** Why `pace` is null once measured. */
  paceReason: string | null
  /** Its Grade from its Momentum Score, Vigor and Conviction. */
  grade: Grade
}

/** A Basket member's Grade reads its Momentum Score. */
const GRADE_LABELS: GradeLabels = { returnLabel: 'Momentum Score', averageOf: 'Members’' }

/**
 * Filterable on Conviction, Vigor and the shared measures, and with "is one
 * of" on Exchange, Market (a member whose Exchange or Market isn't known
 * never matches those) and the Target Pace state; the search reads the
 * ticker, name, ISIN and TradingView Code.
 */
const FILTER_FIELDS = [
  convictionField((row: Row) => row.conviction),
  vigorField((row: Row) => row.vigor),
  ...measureFields((row: Row) => row.indicators),
]
const CHOICE_FIELDS = [
  exchangeField((row: Row) => row.ticker),
  marketField((row: Row) => row.ticker),
  targetPaceChoiceField((row: Row) => row.pace),
  gradeChoiceField((row: Row) => row.grade),
]
const filterText = (row: Row) => [row.member.symbol, row.member.name, ...identifiersOf(row.ticker)]

function rowValue(row: Row, key: MemberKey): Sortable {
  if (isMeasureKey(key)) return measureValue(row.indicators, key)
  if (key === 'symbol') return row.member.symbol
  if (key === 'exchange') return exchangeValue(row.ticker)
  if (key === 'market') return marketValue(row.ticker)
  if (key === TARGET_PACE_KEY) return targetPaceSortValue(row.pace)
  if (key === 'conviction') return row.conviction
  if (key === VIGOR_KEY) return vigorScore(row.vigor)
  if (key === GRADE_KEY) return gradeSortValue(row.grade)
  return row.member.heldIn.length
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
 * A Basket's members ranked by the same measures as the Basket ranking, plus
 * each member's Vigor (from the VigorStore, breakdown on hover). The
 * measures are each member's ticker indicator set from the IndicatorStore, so
 * they match the radar card; "Held in" lists the user's Portfolios holding it,
 * and Conviction is the user's own rating, edited inline (shared with Holdings).
 * Target Pace measures each member against the user's Yearly Target on the
 * calendar year (domain/targetPace/calendarYear: from the year's first close,
 * due on 31 December), as the Basket ranking does; sorted by days ahead,
 * filtered "is one of" on its state.
 * Grade (domain/grade) reads each member's Momentum Score, Vigor and
 * Conviction against the user's Vigor Threshold for this Basket (averaged over
 * every member when so set); breakdown on hover, rule, threshold and counts on
 * the header's ⚙.
 * Exchange and Market, next to the Ticker, tell where each member is listed.
 * Every column sorts (Momentum Score by default); shift-click adds a tie-breaker.
 * The filter bar narrows the rows (measure thresholds, Exchange and Market, a
 * search on ticker, name, ISIN or TradingView Code) before they are sorted and
 * capped. The ⓘ after a ticker tells what it is.
 */
export const BasketMembersTable = observer(function BasketMembersTable({
  members,
  yearlyTarget,
  onOpenPortfolio,
  gradeSetting,
}: {
  members: BasketMember[]
  /** The user's Yearly Target (0.3 = 30%), which Target Pace measures against. */
  yearlyTarget: number
  onOpenPortfolio: (id: number) => void
  /** The user's Vigor Threshold for this Basket's Grades, and how to change it; 50 ± 0, fixed, without. */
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

  // The threshold's average is over every member, whatever the filters show.
  const thresholdSetting = gradeSetting?.threshold ?? DEFAULT_VIGOR_THRESHOLD
  const threshold = useMemo(
    () => resolveVigorThreshold(thresholdSetting, members.map((m) => vigorScore(vigor[m.symbol.toUpperCase()]))),
    [thresholdSetting, members, vigor],
  )

  const rows = useMemo<Row[]>(() => {
    const bySymbol = new Map(indicators.map((ind) => [ind.symbol.toUpperCase(), ind]))
    const tickerBySymbol = new Map(tickers.map((t) => [t.symbol.toUpperCase(), t]))
    const asOf = localTodayIso()
    return members.map((member) => {
      const ind = bySymbol.get(member.symbol.toUpperCase())
      const target = ind ? calendarTargetPace(ind.datedCloses, yearlyTarget, asOf) : null
      const rowVigor = vigor[member.symbol.toUpperCase()]
      const conviction = convictions[member.symbol.toUpperCase()]?.value ?? null
      return {
        member,
        indicators: ind,
        vigor: rowVigor,
        status: ind ? 'ready' : loading ? 'loading' : 'missing',
        conviction,
        ticker: tickerBySymbol.get(member.symbol.toUpperCase()),
        pace: target?.pace ?? null,
        paceReason: target?.reason ?? null,
        grade: gradeOf(
          { return: ind?.momentum.score ?? null, vigor: vigorScore(rowVigor), conviction },
          threshold,
        ),
      }
    })
  }, [members, indicators, loading, convictions, vigor, tickers, yearlyTarget, threshold])
  const counts = useMemo(() => gradeCounts(rows.map((row) => row.grade)), [rows])

  const sort = useMultiSort<MemberKey>([{ key: 'momentum', dir: 'desc' }], SORT_PERSIST)
  const filter = useRowFilters('basketMembers', rows, FILTER_FIELDS, filterText, CHOICE_FIELDS)
  const sorted = useSortedRows(filter.matching, sort.terms, rowValue)
  const top = useTopN(sorted, MEMBER_ROW_LIMIT)
  const docking = useTableDocking('basketMembers')
  /** The Ticker column stays in view while Dock columns is on. */
  const pinned = docking.columns ? styles.pinned : undefined

  const th = (label: string, key: MemberKey, title?: string, numeric = true, className?: string) => (
    <SortableTh label={label} sortKey={key} numeric={numeric} sort={sort} title={title} className={className} />
  )

  if (members.length === 0) return <p className={styles.hint}>This Basket has no members.</p>

  return (
    <>
    <TableToolbar label="Basket members options">
      <FilterBar state={filter} total={rows.length} searchLabel={INSTRUMENT_SEARCH_LABEL} />
      <SortBar sort={sort} labels={SORT_LABELS} />
      <DockToggles docking={docking} />
    </TableToolbar>
    <div className={`${styles.tableWrap} ${docking.boxClassName}`}>
      <table className={styles.table}>
        <thead>
          <tr>
            {th('Ticker', 'symbol', undefined, false, pinned)}
            {th(EXCHANGE_LABEL, 'exchange', EXCHANGE_TITLE, false)}
            {th(MARKET_LABEL, 'market', MARKET_TITLE, false)}
            {th('Held in', 'held', 'Your Portfolios that currently hold it; sorts by how many', false)}
            {th(TARGET_PACE_LABEL, TARGET_PACE_KEY, CALENDAR_TARGET_PACE_TITLE)}
            {th(CONVICTION_LABEL, 'conviction', CONVICTION_TITLE)}
            <VigorHeader sort={sort} />
            <GradeHeader sort={sort} threshold={threshold} counts={counts} labels={GRADE_LABELS} setting={gradeSetting} />
            <MeasureHeaders sort={sort} />
          </tr>
        </thead>
        <tbody>
          {top.visible.map((row) => {
            const { member } = row
            return (
              <tr key={member.symbol}>
                <td className={pinned}>
                  <span className={styles.strong}>{member.symbol}</span>
                  <InstrumentInfo symbol={member.symbol} name={member.name} details={detailsOf(row.ticker)} />
                  {member.name && <div className={detail.muted}>{member.name}</div>}
                </td>
                <ExchangeCell ticker={row.ticker} emptyClassName={detail.muted} />
                <MarketCell ticker={row.ticker} emptyClassName={detail.muted} />
                <td>
                  {member.heldIn.length === 0 ? (
                    <span className={detail.muted}>—</span>
                  ) : (
                    <span className={detail.heldIn}>
                      {member.heldIn.map((p) => (
                        <button
                          key={p.id}
                          type="button"
                          className={detail.held}
                          onClick={() => onOpenPortfolio(p.id)}
                        >
                          {p.name}
                        </button>
                      ))}
                    </span>
                  )}
                </td>
                <TargetPaceCell
                  pace={row.pace}
                  loading={row.status === 'loading'}
                  emptyTitle={paceTitle(row)}
                  className={styles.num}
                  emptyClassName={detail.muted}
                />
                <ConvictionCell symbol={member.symbol} />
                <VigorCell vigor={row.vigor} emptyClassName={detail.muted} loading={vigorLoading || loading} />
                <GradeCell
                  grade={row.grade}
                  labels={GRADE_LABELS}
                  loading={vigorLoading || loading || convictionsLoading}
                />
                <MeasureCells
                  indicators={row.indicators}
                  emptyClassName={detail.muted}
                  emptyText={row.status === 'loading' ? '…' : '—'}
                  emptyTitle={emptyTitle(row)}
                />
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
    {top.canExpand && <ShowMore expanded={top.expanded} total={top.total} onToggle={top.toggle} />}
    </>
  )
})
