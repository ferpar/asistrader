import { useMemo, useState } from 'react'
import { symbol, symbolCircle, symbolSquare, symbolTriangle, type NumberValue } from 'd3'
import { XAxis, YAxis } from '../../components/charts/Axes'
import { ChartTooltip, type TooltipRow, type TooltipState } from '../../components/charts/ChartTooltip'
import chartStyles from '../../components/charts/charts.module.css'
import { measureColumn, measureValue, type MeasureKey } from '../../components/table/measureColumns'
import { gradeTitle, type GradeLabels } from '../../components/table/gradeColumn'
import { fmtConviction } from '../../domain/conviction/format'
import { fmtVigorThreshold } from '../../domain/grade/grade'
import type { GradeLetter, ResolvedVigorThreshold } from '../../domain/grade/types'
import { RSI_OVERBOUGHT, RSI_OVERSOLD } from '../../domain/radar/indicators'
import { usePersistedChoice } from '../../hooks/usePersistedChoice'
import { fmtOptionalPct } from './format'
import {
  DEFAULT_X,
  DEFAULT_Y,
  layoutMap,
  MAP_AXES,
  MAP_AXIS_KEYS,
  MAP_H,
  MAP_W,
  mapAxis,
  PLOT,
  placeLabels,
  type GradeMapRow,
  type MapAxis,
  type MapAxisKey,
  type MapPoint,
} from './gradeMapLayout'
import styles from './GradeMap.module.css'

const { left: LEFT, right: RIGHT, top: TOP, bottom: BOTTOM } = PLOT

const SHAPES = { A: symbolCircle, B: symbolSquare, C: symbolTriangle }
const LEGEND: { letter: GradeLetter | null; text: string }[] = [
  { letter: 'A', text: 'A: keep' },
  { letter: 'B', text: 'B: watch' },
  { letter: 'C', text: 'C: candidate to exit' },
  { letter: null, text: 'No Grade' },
]
/** Read in the tooltip besides the Holding's own figures. */
const TOOLTIP_MEASURES: MeasureKey[] = ['momentum', 'cleanMomentum', 'bullish', 'lrSlope', 'trendRate', 'rsi']

/** A Grade's mark, all of the same area for a given radius. */
const markPath = (letter: GradeLetter | null, r: number) =>
  symbol(letter ? SHAPES[letter] : symbolCircle, Math.PI * r * r)() ?? ''
const markClass = (letter: GradeLetter | null) => `${styles.mark} ${letter ? styles[letter] : styles.none}`

/** The pinned axes of a Holding, each with its arrow and real value: "▲ 412.00%". */
function pinnedText(p: MapPoint, xAxis: MapAxis, yAxis: MapAxis): string {
  const parts: string[] = []
  if (p.pinX) parts.push(`${p.pinX === 'high' ? '▶' : '◀'} ${xAxis.format(xAxis.value(p.row)!)}`)
  if (p.pinY) parts.push(`${p.pinY === 'high' ? '▲' : '▼'} ${yAxis.format(yAxis.value(p.row)!)}`)
  return parts.join(' ')
}

/**
 * The Grade Map (see GLOSSARY.md): the Holdings placed by two measures of the
 * user's choice (saved for every Portfolio), sized by Weight, coloured and
 * shaped by Grade and labelled with their Conviction. On the default axes,
 * Vigor and Unrealized Gain, position explains the Grade: only the top right
 * can be an A and only the bottom left a C, which the Vigor Threshold and the
 * zero line mark out. Holdings far off the scale are pinned to the edge with
 * their real value; those without a value on an axis are listed beneath.
 * Clicking a Holding hands its ticker to `onSelect`.
 */
export function GradeMap<R extends GradeMapRow>({
  rows,
  allRows,
  threshold,
  labels,
  loading = false,
  measureGap,
  onSelect,
}: {
  /** The Holdings to show (those matching the table's filters). */
  rows: readonly R[]
  /** Every Holding of the Portfolio: bubbles are sized against the heaviest. */
  allRows: readonly R[]
  threshold: ResolvedVigorThreshold
  /** How a Grade names its inputs. */
  labels: GradeLabels
  /** Some measures may still be on their way. */
  loading?: boolean
  /** Why a Holding has no radar measure (Momentum Score, Bullish, ...). */
  measureGap: (row: R) => string
  onSelect: (ticker: string) => void
}) {
  const [xKey, setXKey] = usePersistedChoice<MapAxisKey>('chart:gradeMap:x', MAP_AXIS_KEYS, DEFAULT_X)
  const [yKey, setYKey] = usePersistedChoice<MapAxisKey>('chart:gradeMap:y', MAP_AXIS_KEYS, DEFAULT_Y)
  // The Holdings under the pointer and the keyboard focus; the pointer's is described.
  const [hovered, setHovered] = useState<string | null>(null)
  const [focused, setFocused] = useState<string | null>(null)
  const xAxis = mapAxis(xKey)
  const yAxis = mapAxis(yKey)

  const { layout, texts } = useMemo(() => {
    const maxWeight = Math.max(0, ...allRows.map((row) => row.holding.weight ?? 0))
    const layout = layoutMap(rows, xAxis, yAxis, maxWeight)
    const texts = placeLabels(layout.points, (p) =>
      [p.ticker, fmtConviction(p.row.conviction), pinnedText(p, xAxis, yAxis)].filter(Boolean).join(' '),
    )
    return { layout, texts }
  }, [rows, allRows, xAxis, yAxis])
  const { x, y, points, missing } = layout
  const pinned = points.filter((p) => p.pinX || p.pinY)

  /** Picking the measure the other axis shows swaps the two. */
  const changeX = (key: MapAxisKey) => {
    if (key === yKey) setYKey(xKey)
    setXKey(key)
  }
  const changeY = (key: MapAxisKey) => {
    if (key === xKey) setXKey(yKey)
    setYKey(key)
  }
  const reset = () => {
    setXKey(DEFAULT_X)
    setYKey(DEFAULT_Y)
  }

  const gradeText = (row: R) => (row.grade.letter === null && loading ? 'Grade: measuring…' : gradeTitle(row.grade, labels))

  const gapText = (row: R, axis: MapAxis) => {
    const reason = axis.missing === undefined ? measureGap(row) : axis.key === 'vigor' && loading ? 'measuring…' : axis.missing
    return `no ${axis.label}: ${reason}`
  }

  const describe = (p: MapPoint<R>): TooltipState => {
    const h = p.row.holding
    const measures = TOOLTIP_MEASURES.map((key): TooltipRow => {
      const value = measureValue(p.row.indicators, key)
      return { label: measureColumn(key).label, value: value === null ? '—' : measureColumn(key).format(value) }
    })
    const own = (key: MapAxisKey): TooltipRow => {
      const axis = mapAxis(key)
      const value = axis.value(p.row)
      return { label: axis.label, value: value === null ? '—' : axis.format(value) }
    }
    return {
      xPct: (p.cx / MAP_W) * 100,
      yPct: (p.cy / MAP_H) * 100,
      below: p.cy < MAP_H / 2,
      title: h.name ? `${h.ticker} · ${h.name}` : h.ticker,
      note: gradeText(p.row),
      rows: [
        { label: 'Weight', value: fmtOptionalPct(h.weight) },
        own('gain'),
        own('xirr'),
        own('vigor'),
        { label: 'Conviction', value: fmtConviction(p.row.conviction) },
        own('daysOpen'),
        ...measures,
      ],
    }
  }
  const described = points.find((p) => p.ticker === hovered) ?? points.find((p) => p.ticker === focused)

  const axisSelect = (name: string, value: MapAxisKey, change: (key: MapAxisKey) => void) => (
    <label className={styles.axisSelect}>
      {name}
      <select value={value} onChange={(e) => change(e.target.value as MapAxisKey)}>
        {MAP_AXES.map((a) => (
          <option key={a.key} value={a.key}>
            {a.label}
          </option>
        ))}
      </select>
    </label>
  )

  return (
    <figure className={`${chartStyles.figure} ${styles.map}`} aria-label="Grade Map">
      <div className={styles.head}>
        <p className={chartStyles.chartTitle}>
          Grade Map <span className={styles.muted}>
            · {rows.length < allRows.length && `${rows.length} of ${allRows.length} `}Holdings, sized by Weight
          </span>
        </p>
        <div className={styles.controls}>
          {axisSelect('Across', xKey, changeX)}
          {axisSelect('Up', yKey, changeY)}
          <button type="button" onClick={reset} disabled={xKey === DEFAULT_X && yKey === DEFAULT_Y}>
            Reset
          </button>
        </div>
      </div>

      {points.length === 0 ? (
        <p className={chartStyles.empty}>
          {rows.length === 0
            ? 'No Holdings match the filters.'
            : loading
              ? 'Measuring…'
              : `No Holding has both ${xAxis.label} and ${yAxis.label}.`}
        </p>
      ) : (
        <div className={chartStyles.chartFrame}>
          <svg
            className={chartStyles.chart}
            viewBox={`0 0 ${MAP_W} ${MAP_H}`}
            preserveAspectRatio="xMidYMid meet"
            role="group"
            aria-label={`Holdings by ${xAxis.label} and ${yAxis.label}`}
          >
            <rect className={styles.frame} x={LEFT} y={TOP} width={RIGHT - LEFT} height={BOTTOM - TOP} />
            <Guides axis={xAxis} scale={x} vertical threshold={threshold} averageOf={labels.averageOf} />
            <Guides axis={yAxis} scale={y} vertical={false} threshold={threshold} averageOf={labels.averageOf} />
            <GradeCorners xKey={xKey} yKey={yKey} x={x} y={y} threshold={threshold} />
            <XAxis scale={x} top={BOTTOM} ticks={8} format={tickFormat(xAxis, x, 8)} />
            <YAxis scale={y} left={LEFT} ticks={6} format={tickFormat(yAxis, y, 6)} />
            <text className={chartStyles.axisLabel} x={(LEFT + RIGHT) / 2} y={MAP_H - 8} textAnchor="middle">
              {xAxis.label}
            </text>
            <text
              className={chartStyles.axisLabel}
              transform={`translate(14, ${(TOP + BOTTOM) / 2}) rotate(-90)`}
              textAnchor="middle"
            >
              {yAxis.label}
            </text>
            {points.map((p) => (
              <g
                key={p.ticker}
                className={styles.point}
                transform={`translate(${p.cx}, ${p.cy})`}
                role="button"
                tabIndex={0}
                aria-label={`${p.ticker}, ${gradeText(p.row)}. Show in the table`}
                onMouseEnter={() => setHovered(p.ticker)}
                onMouseLeave={() => setHovered(null)}
                onFocus={() => setFocused(p.ticker)}
                onBlur={() => setFocused(null)}
                onClick={() => onSelect(p.ticker)}
                onKeyDown={(e) => {
                  if (e.key !== 'Enter' && e.key !== ' ') return
                  e.preventDefault()
                  onSelect(p.ticker)
                }}
              >
                <path className={markClass(p.row.grade.letter)} d={markPath(p.row.grade.letter, p.r)} />
              </g>
            ))}
            {texts.map((t) => (
              <text key={t.ticker} className={styles.label} x={t.x} y={t.y} dy="0.32em" textAnchor={t.anchor}>
                {t.text}
              </text>
            ))}
          </svg>
          <ChartTooltip tooltip={described ? describe(described) : null} />
        </div>
      )}

      <div className={chartStyles.legend}>
        {LEGEND.map(({ letter, text }) => (
          <span key={text} className={chartStyles.legendItem}>
            <svg width={14} height={14} viewBox="-7 -7 14 14" aria-hidden="true">
              <path className={markClass(letter)} d={markPath(letter, 4.5)} />
            </svg>
            {text}
          </span>
        ))}
        <span>Labels: ticker and Conviction</span>
      </div>
      {pinned.length > 0 && (
        <p className={styles.note}>
          Off the scale, at the edge: {pinned.map((p) => `${p.ticker} ${pinnedText(p, xAxis, yAxis)}`).join(', ')}
        </p>
      )}
      {missing.length > 0 && (
        <p className={styles.note}>
          Not on the map: {missing.map((m) => `${m.row.holding.ticker} (${m.axes.map((axis) => gapText(m.row, axis)).join('; ')})`).join(', ')}
        </p>
      )}
    </figure>
  )
}

type Scale = ReturnType<typeof layoutMap>['x']

function tickFormat(axis: MapAxis, scale: Scale, ticks: number) {
  const format = scale.tickFormat(ticks, axis.percent ? '%' : undefined)
  return (v: NumberValue) => format(v)
}

/** An axis' reference lines: zero for a signed measure, the Vigor Threshold, the RSI zones. */
function Guides({
  axis,
  scale,
  vertical,
  threshold,
  averageOf,
}: {
  axis: MapAxis
  scale: Scale
  vertical: boolean
  threshold: ResolvedVigorThreshold
  averageOf: string
}) {
  const guide = (value: number, className: string) => {
    const at = scale(value)
    const ends = vertical ? { x1: at, x2: at, y1: TOP, y2: BOTTOM } : { x1: LEFT, x2: RIGHT, y1: at, y2: at }
    return <line key={value} className={className} {...ends} />
  }
  if (axis.key === 'rsi') return <>{[RSI_OVERSOLD, RSI_OVERBOUGHT].map((v) => guide(v, chartStyles.gridLine))}</>
  if (axis.signed) return guide(0, styles.zero)
  if (axis.key !== 'vigor' || threshold.center === null) return null
  const from = scale(Math.max(0, threshold.center - threshold.margin))
  const to = scale(Math.min(100, threshold.center + threshold.margin))
  const band = vertical
    ? { x: from, y: TOP, width: to - from, height: BOTTOM - TOP }
    : { x: LEFT, y: to, width: RIGHT - LEFT, height: from - to }
  return (
    <g>
      <title>{`Vigor Threshold: ${fmtVigorThreshold(threshold, averageOf)}`}</title>
      {threshold.margin > 0 && <rect className={styles.band} data-testid="vigor-band" {...band} />}
      {guide(threshold.center, styles.threshold)}
    </g>
  )
}

/**
 * With Vigor against Unrealized Gain, either way round: the corner where a
 * positive Conviction makes an A, and the one where a negative one makes a C.
 * A corner too small for its text goes unnamed.
 */
function GradeCorners({
  xKey,
  yKey,
  x,
  y,
  threshold,
}: {
  xKey: MapAxisKey
  yKey: MapAxisKey
  x: Scale
  y: Scale
  threshold: ResolvedVigorThreshold
}) {
  const gradeAxes = (xKey === 'vigor' && yKey === 'gain') || (xKey === 'gain' && yKey === 'vigor')
  if (!gradeAxes || threshold.center === null) return null
  const rising = threshold.center + threshold.margin
  const falling = threshold.center - threshold.margin
  const from = (key: MapAxisKey, vigor: number) => (key === 'vigor' ? vigor : 0)
  const fits = (width: number, height: number) => width >= 130 && height >= 40
  return (
    <>
      {fits(RIGHT - x(from(xKey, rising)), y(from(yKey, rising)) - TOP) && (
        <text className={styles.corner} x={RIGHT - 8} y={TOP + 16} textAnchor="end">
          A if Conviction &gt; 0
        </text>
      )}
      {fits(x(from(xKey, falling)) - LEFT, BOTTOM - y(from(yKey, falling))) && (
        <text className={styles.corner} x={LEFT + 8} y={BOTTOM - 8}>
          C if Conviction &lt; 0
        </text>
      )}
    </>
  )
}
