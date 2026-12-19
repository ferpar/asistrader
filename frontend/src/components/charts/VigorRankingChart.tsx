import { useLayoutEffect, useMemo, useRef, useState, type MouseEvent } from 'react'
import { line, scaleLinear, scaleTime, timeFormat } from 'd3'
import { XAxis, YAxis } from './Axes'
import { ChartTooltip, useTooltip } from './ChartTooltip'
import { swatchBackground } from './RebasedLineChart'
import { usePersistedChoice } from '../../hooks/usePersistedChoice'
import type { VigorHistory } from '../../domain/vigor/types'
import {
  DEFAULT_ORDER,
  DEFAULT_TOP,
  DEFAULT_WINDOW,
  RANKING_ORDERS,
  RANKING_WINDOWS,
  emphasisOf,
  layoutLabels,
  rankingView,
  subsetHistory,
  toggleHighlight,
  topN,
  type Emphasis,
  type RankedSeries,
  type RankingOrder,
  type RankingWindow,
} from '../../domain/vigor/ranking'
import chartStyles from './charts.module.css'
import styles from './VigorRankingChart.module.css'

/** Height of one name on the right, and the least room a rank gets. */
const ROW = 18
const MIN_PLOT_H = 200
const M = { top: 10, right: 18, bottom: 28, left: 34 }
/** Width used before the frame is measured (and in tests, where nothing has a size). */
const FALLBACK_WIDTH = 720
const DASH = '5 3'
const PALETTE_SIZE = 8

const ORDER_LABELS: Record<RankingOrder, string> = { today: "Today's rank", ma20: '20-day average' }
const fmtMonth = timeFormat('%b %y')
const fmtDay = timeFormat('%d %b')
/** x-axis ticks per window: days for the short ones, months (at most one tick each) for the long ones. */
const X_TICKS: Record<RankingWindow, { max: number; format: (d: Date) => string }> = {
  '1M': { max: 8, format: fmtDay },
  '3M': { max: 7, format: fmtDay },
  '6M': { max: 6, format: fmtMonth },
  '1Y': { max: 12, format: fmtMonth },
}

/**
 * The colour of the series in display place `i`: the leaders take the
 * categorical palette in order, the rest the muted ink (the palette is never
 * cycled).
 */
export function rankingColor(i: number): string {
  return i < PALETTE_SIZE ? `var(--series-${i + 1})` : 'var(--color-text-muted)'
}

/** The frame's width, kept up to date as it resizes. */
function useWidth() {
  const ref = useRef<HTMLDivElement | null>(null)
  const [width, setWidth] = useState(FALLBACK_WIDTH)
  useLayoutEffect(() => {
    const el = ref.current
    if (!el) return
    const update = () => {
      const w = el.getBoundingClientRect().width
      if (w > 0) setWidth(w)
    }
    update()
    if (typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(update)
    observer.observe(el)
    return () => observer.disconnect()
  }, [])
  return { ref, width }
}

/** Whole-rank ticks, at most about ten of them, always including 1. */
function rankTicks(maxRank: number): number[] {
  const step = Math.max(1, Math.ceil(maxRank / 10))
  const ticks = [1]
  for (let r = step === 1 ? 2 : step; r <= maxRank; r += step) ticks.push(r)
  return ticks
}

/** The last day of the window a series is ranked on. */
function lastRanked(s: RankedSeries): { index: number; rank: number } | null {
  for (let i = s.rank.length - 1; i >= 0; i--) {
    const r = s.rank[i]
    if (r !== null) return { index: i, rank: r }
  }
  return null
}

interface VigorRankingChartProps {
  /** The ranked Vigor history; null until loaded. */
  history: VigorHistory | null
  loading: boolean
  error: string | null
  title: string
  /** What is ranked, before the shared caption. */
  note?: string
  /** Remembers this chart's window and ordering: `asistrader:vigor-ranking:<key>:…`. */
  storageKey: string
  emptyText: string
  /**
   * The ids (`seriesId`) of the series to show, re-ranked among themselves
   * day by day; every series, with the history's own ranks, when null or absent.
   */
  subset?: ReadonlySet<string> | null
}

/**
 * A bump chart of a Vigor ranking over time (BCR, TTRR): rank 1 on top,
 * today on the right edge, one line per series with its name on the right at
 * today's rank. Names toggle a highlight; the top 10 show until "show more".
 * The window and the ordering of the names are remembered per chart. Given a
 * subset, only those series show, ranked 1…N among themselves, and the chart
 * says how many of all the series it shows.
 */
export function VigorRankingChart({
  history,
  loading,
  error,
  title,
  note,
  storageKey,
  emptyText,
  subset = null,
}: VigorRankingChartProps) {
  const [win, setWin] = usePersistedChoice(
    `vigor-ranking:${storageKey}:window`,
    RANKING_WINDOWS,
    DEFAULT_WINDOW,
  )
  const [order, setOrder] = usePersistedChoice(`vigor-ranking:${storageKey}:order`, RANKING_ORDERS, DEFAULT_ORDER)
  const [highlighted, setHighlighted] = useState<string[]>([])
  const [showAll, setShowAll] = useState(false)

  const scoped = useMemo(() => (history && subset ? subsetHistory(history, subset) : history), [history, subset])
  const view = useMemo(() => (scoped ? rankingView(scoped, win, order) : null), [scoped, win, order])
  const shown = view ? topN(view.ranked, showAll ? null : DEFAULT_TOP) : []
  const hasBenchmarks = shown.some((s) => s.kind === 'benchmark')

  let body
  if (error && !view) body = <p className={styles.error}>{error}</p>
  else if (!view) body = <p className={chartStyles.empty}>{loading ? 'Loading…' : emptyText}</p>
  else if (view.ranked.length === 0)
    body = <p className={chartStyles.empty}>{subset ? 'Nothing to rank among the filtered series.' : emptyText}</p>
  else
    body = (
      <BumpPlot
        dates={view.dates}
        shown={shown}
        highlighted={highlighted}
        onToggle={(id) => setHighlighted((h) => toggleHighlight(h, id))}
        rankingWindow={win}
        title={title}
      />
    )

  return (
    <figure className={chartStyles.figure}>
      <p className={chartStyles.chartTitle}>{title}</p>
      <p className={chartStyles.chartCaption}>
        {note && <>{note} </>}
        Rank 1 is the highest Vigor that day. Names are ordered by{' '}
        {order === 'today' ? "today's rank" : 'their 20-day average rank'}; click names to highlight them.
        {hasBenchmarks && ' Benchmarks are dashed.'}
      </p>
      <div className={styles.controls}>
        <Segmented
          label="Window"
          options={RANKING_WINDOWS.map((w) => [w, w] as const)}
          value={win}
          onChange={setWin}
        />
        <Segmented
          label="Order"
          options={RANKING_ORDERS.map((o) => [o, ORDER_LABELS[o]] as const)}
          value={order}
          onChange={setOrder}
        />
        {highlighted.length > 0 && (
          <button type="button" className={styles.linkButton} onClick={() => setHighlighted([])}>
            Clear highlight
          </button>
        )}
        {subset && history && scoped && (
          <span className={styles.muted}>
            Showing {scoped.series.length} of {history.series.length}, ranked among themselves
          </span>
        )}
        {loading && view && <span className={styles.muted}>Updating…</span>}
      </div>
      {error && view && <p className={styles.error}>{error}</p>}
      {body}
      {view && view.ranked.length > DEFAULT_TOP && (
        <button type="button" className={styles.linkButton} onClick={() => setShowAll((v) => !v)}>
          {showAll ? `Show top ${DEFAULT_TOP}` : `Show more (${view.ranked.length - DEFAULT_TOP})`}
        </button>
      )}
      {view && view.unranked.length > 0 && (
        <p className={chartStyles.chartCaption}>
          No Vigor history in this window: {view.unranked.map((s) => s.name).join(', ')}.
        </p>
      )}
    </figure>
  )
}

function Segmented<T extends string>({
  label,
  options,
  value,
  onChange,
}: {
  label: string
  options: readonly (readonly [T, string])[]
  value: T
  onChange: (value: T) => void
}) {
  return (
    <div className={styles.segmented} role="group" aria-label={label}>
      <span className={styles.segmentedLabel}>{label}</span>
      {options.map(([v, text]) => (
        <button
          key={v}
          type="button"
          className={v === value ? `${styles.segment} ${styles.segmentOn}` : styles.segment}
          aria-pressed={v === value}
          onClick={() => onChange(v)}
        >
          {text}
        </button>
      ))}
    </div>
  )
}

const LINE_WIDTH: Record<Emphasis, number> = { normal: 1.75, highlighted: 3, dimmed: 1.25 }
const LINE_OPACITY: Record<Emphasis, number> = { normal: 0.9, highlighted: 1, dimmed: 0.15 }
/** Dimmed lines first, highlighted last, so they draw on top. */
const DRAW_ORDER: Record<Emphasis, number> = { dimmed: 0, normal: 1, highlighted: 2 }

function BumpPlot({
  dates,
  shown,
  highlighted,
  onToggle,
  rankingWindow,
  title,
}: {
  dates: string[]
  shown: RankedSeries[]
  highlighted: string[]
  onToggle: (id: string) => void
  rankingWindow: RankingWindow
  title: string
}) {
  const { ref, width } = useWidth()
  const { tooltip, show, hide } = useTooltip()
  const [hoverIdx, setHoverIdx] = useState<number | null>(null)

  const labelW = Math.round(Math.min(200, Math.max(84, width * 0.3)))
  const svgW = Math.max(160, width - labelW)
  const plotH = Math.max(MIN_PLOT_H, shown.length * ROW)
  const H = M.top + plotH + M.bottom
  const plotBottom = M.top + plotH

  const times = useMemo(() => dates.map((d) => new Date(d)), [dates])
  const maxRank = Math.max(2, shown.length, ...shown.flatMap((s) => s.rank.filter((r): r is number => r !== null)))
  const ticks = useMemo(() => rankTicks(maxRank), [maxRank])
  const x = scaleTime()
    .domain([times[0], times[times.length - 1]])
    .range([M.left, svgW - M.right])
  const y = scaleLinear().domain([1, maxRank]).range([M.top, plotBottom])

  const shownIds = shown.map((s) => s.id)
  const ends = shown.map(lastRanked)
  const endYs = ends.map((end) => (end ? y(end.rank) : plotBottom))
  const labelYs = layoutLabels(endYs, ROW, M.top, plotBottom)
  const plotted = shown.map((s, i) => {
    const emphasis = emphasisOf(highlighted, shownIds, s.id)
    const color = rankingColor(i)
    return {
      s,
      emphasis,
      // A highlighted line past the palette is lifted from the muted ink to the text colour.
      color: emphasis === 'highlighted' && i >= PALETTE_SIZE ? 'var(--color-text)' : color,
      end: ends[i],
      endY: endYs[i],
      labelY: labelYs[i],
    }
  })
  const path = line<number | null>()
    .defined((r) => r !== null)
    .x((_, i) => x(times[i]))
    .y((r) => y(r as number))

  const hover = (i: number, e: MouseEvent<SVGRectElement>) => {
    setHoverIdx(i)
    const box = e.currentTarget.ownerSVGElement?.getBoundingClientRect()
    const yPct = box && box.height > 0 ? ((e.clientY - box.top) / box.height) * 100 : 50
    show({
      xPct: (x(times[i]) / svgW) * 100,
      yPct,
      title: dates[i],
      rows: plotted
        .filter((p) => p.emphasis !== 'dimmed' && p.s.rank[i] !== null)
        .sort((a, b) => (a.s.rank[i] as number) - (b.s.rank[i] as number))
        .map((p) => {
          const vigor = p.s.vigor[i]
          return {
            label: p.s.name,
            value: `#${p.s.rank[i]} · Vigor ${vigor === null ? '—' : vigor.toFixed(0)}`,
          }
        }),
    })
  }

  return (
    <div ref={ref} className={styles.plot}>
      <div className={chartStyles.chartFrame} style={{ width: svgW }}>
        <svg
          className={styles.svg}
          width={svgW}
          height={H}
          viewBox={`0 0 ${svgW} ${H}`}
          role="img"
          aria-label={`${title}: ${shown.map((s) => s.name).join(', ')}`}
        >
          {ticks.map((r) => (
            <line key={`grid-${r}`} className={chartStyles.gridLine} x1={M.left} x2={svgW - M.right} y1={y(r)} y2={y(r)} />
          ))}
          {hoverIdx !== null && (
            <line
              className={chartStyles.hoverGuide}
              x1={x(times[hoverIdx])}
              x2={x(times[hoverIdx])}
              y1={M.top}
              y2={plotBottom}
            />
          )}
          {[...plotted]
            .reverse()
            .sort((a, b) => DRAW_ORDER[a.emphasis] - DRAW_ORDER[b.emphasis])
            .map(({ s, color: stroke, emphasis, end, endY, labelY }) => {
              return (
                <g key={s.id} opacity={LINE_OPACITY[emphasis]} data-emphasis={emphasis} data-series={s.id}>
                  <path
                    d={path(s.rank) ?? ''}
                    fill="none"
                    stroke={stroke}
                    strokeWidth={LINE_WIDTH[emphasis]}
                    strokeDasharray={s.kind === 'benchmark' ? DASH : undefined}
                    strokeLinejoin="round"
                  />
                  {end && (
                    <>
                      <circle cx={x(times[end.index])} cy={endY} r={emphasis === 'highlighted' ? 4 : 3} fill={stroke} />
                      <line
                        className={styles.connector}
                        x1={x(times[end.index]) + 4}
                        y1={endY}
                        x2={svgW}
                        y2={labelY}
                        stroke={stroke}
                      />
                    </>
                  )}
                </g>
              )
            })}
          {hoverIdx !== null &&
            plotted.map((p) => {
              const r = p.s.rank[hoverIdx]
              return r === null || p.emphasis === 'dimmed' ? null : (
                <circle
                  key={`dot-${p.s.id}`}
                  className={chartStyles.dotActive}
                  cx={x(times[hoverIdx])}
                  cy={y(r)}
                  r={4}
                  fill={p.color}
                />
              )
            })}
          <XAxis
            scale={x}
            top={plotBottom + 4}
            ticks={Math.max(2, Math.min(X_TICKS[rankingWindow].max, Math.floor(svgW / 90)))}
            format={X_TICKS[rankingWindow].format}
          />
          <YAxis scale={y} left={M.left - 4} tickValues={ticks} format={(v) => String(v)} />
          {times.map((t, i) => {
            const px = x(t)
            const left = i === 0 ? M.left : (x(times[i - 1]) + px) / 2
            const right = i === times.length - 1 ? svgW - M.right : (px + x(times[i + 1])) / 2
            return (
              <rect
                key={`hit-${dates[i]}`}
                className={chartStyles.hitArea}
                x={left}
                y={M.top}
                width={Math.max(0, right - left)}
                height={plotH}
                onMouseMove={(e) => hover(i, e)}
                onMouseLeave={() => {
                  setHoverIdx(null)
                  hide()
                }}
              />
            )
          })}
        </svg>
        <ChartTooltip tooltip={tooltip} />
      </div>
      <div className={styles.labels} style={{ width: labelW, height: H }} role="group" aria-label="Series">
        {plotted.map(({ s, color: stroke, emphasis, labelY }) => {
          const average = s.maRank === null ? '—' : s.maRank.toFixed(1)
          return (
            <button
              key={s.id}
              type="button"
              className={`${styles.label} ${styles[emphasis]}`}
              style={{ top: labelY - ROW / 2, height: ROW }}
              aria-pressed={emphasis === 'highlighted'}
              title={`${s.name}: rank ${s.todayRank ?? '—'} today, ${average} on 20-day average`}
              onClick={() => onToggle(s.id)}
            >
              <span className={styles.swatch} style={{ background: swatchBackground(stroke, s.kind === 'benchmark') }} />
              <span className={styles.rank}>{s.todayRank ?? '—'}</span>
              <span className={styles.name}>{s.name}</span>
            </button>
          )
        })}
      </div>
    </div>
  )
}
