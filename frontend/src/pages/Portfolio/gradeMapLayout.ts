import { quantileSorted, scaleLinear, type ScaleLinear } from 'd3'
import { fmtPct, fmtXirr } from '../../components/portfolio/format'
import { measureColumn, measureValue, type MeasureKey } from '../../components/table/measureColumns'
import { vigorScore } from '../../components/table/vigorColumn'
import type { ConvictionValue } from '../../domain/conviction/types'
import type { Grade } from '../../domain/grade/types'
import type { Holding } from '../../domain/portfolio/types'
import type { TickerIndicators } from '../../domain/radar/types'
import type { Vigor } from '../../domain/vigor/types'

/**
 * The Grade Map's axes, scales and layout (see GLOSSARY.md), apart from its
 * drawing (GradeMap.tsx).
 */

/** What the map reads of a Holdings table row. */
export interface GradeMapRow {
  holding: Holding
  indicators: TickerIndicators | undefined
  vigor: Vigor | undefined
  conviction: ConvictionValue | null
  grade: Grade
}

export type MapAxisKey =
  | 'vigor'
  | 'gain'
  | 'xirr'
  | 'daysOpen'
  | Extract<MeasureKey, 'momentum' | 'cleanMomentum' | 'bullish' | 'trendRate' | 'rsi'>

export interface MapAxis {
  key: MapAxisKey
  label: string
  value: (row: GradeMapRow) => number | null
  format: (value: number) => string
  /** A fraction shown as a percentage: its ticks are percentages. */
  percent?: boolean
  /** Where the axis always runs, for a measure with fixed bounds; fitted to the Holdings without. */
  domain?: [number, number]
  /** The measure can be negative: 0 is a guide, and has room on both sides. */
  signed?: boolean
  /** Why a Holding may have no value. */
  missing: string
}

const finite = (value: number | null | undefined): number | null =>
  typeof value === 'number' && Number.isFinite(value) ? value : null

function measureAxis(
  key: Extract<MapAxisKey, MeasureKey>,
  label: string,
  rest: Pick<MapAxis, 'domain' | 'signed'>,
): MapAxis {
  const column = measureColumn(key)
  return {
    key,
    label,
    value: (row) => finite(measureValue(row.indicators, key)),
    format: column.format,
    percent: column.percent,
    missing: `no ${label}: not enough price history`,
    ...rest,
  }
}

/**
 * The measures an axis can show. Left out: LR50 %/d (Trend %/yr is the same
 * figure × 365), and Grade and Conviction (so few values that Holdings would
 * pile up).
 */
export const MAP_AXES: readonly MapAxis[] = [
  {
    key: 'vigor',
    label: 'Vigor',
    value: (row) => finite(vigorScore(row.vigor)),
    format: (v) => v.toFixed(0),
    domain: [0, 100],
    missing: 'no Vigor: not scored',
  },
  {
    key: 'gain',
    label: 'Unrealized Gain %',
    value: (row) => finite(row.holding.unrealizedGainPct),
    format: fmtPct,
    percent: true,
    signed: true,
    missing: 'no Unrealized Gain %',
  },
  {
    key: 'xirr',
    label: 'XIRR',
    value: (row) => finite(row.holding.xirr),
    format: fmtXirr,
    percent: true,
    signed: true,
    missing: 'no XIRR: it needs a Lot at least 30 days old',
  },
  {
    key: 'daysOpen',
    label: 'Days open',
    value: (row) => finite(row.holding.weightedDaysOpen),
    format: (v) => v.toFixed(0),
    missing: 'no Days open',
  },
  measureAxis('momentum', 'Momentum Score', { signed: true }),
  measureAxis('cleanMomentum', 'Clean Momentum', { signed: true }),
  // Half a step of room, so a 0 or a 10 isn't drawn on the frame.
  measureAxis('bullish', 'Bullish', { domain: [-0.5, 10.5] }),
  measureAxis('trendRate', 'Trend %/yr', { signed: true }),
  measureAxis('rsi', 'RSI', { domain: [0, 100] }),
]

export const MAP_AXIS_KEYS = MAP_AXES.map((a) => a.key)
/** The two measures a Grade reads besides Conviction, so position explains it. */
export const DEFAULT_X: MapAxisKey = 'vigor'
export const DEFAULT_Y: MapAxisKey = 'gain'

export const mapAxis = (key: MapAxisKey): MapAxis => MAP_AXES.find((a) => a.key === key)!

/**
 * The range that shows the bulk of `values`. One far outside it (over 3
 * interquartile ranges beyond the quartiles) is left out, to be pinned to the
 * edge, but only when keeping it would squash the others into less than half
 * the axis. 0 is always in the range.
 */
export function fitDomain(values: readonly number[], signed: boolean): [number, number] {
  const sorted = [...values].sort((a, b) => a - b)
  const span = (of: number[]): [number, number] => [Math.min(0, ...of), Math.max(0, ...of)]
  let [lo, hi] = span(sorted)
  if (sorted.length > 0) {
    const q1 = quantileSorted(sorted, 0.25)!
    const q3 = quantileSorted(sorted, 0.75)!
    const fence = 3 * (q3 - q1)
    const [bulkLo, bulkHi] = span(sorted.filter((v) => v >= q1 - fence && v <= q3 + fence))
    if (bulkHi > bulkLo && hi - lo > 2 * (bulkHi - bulkLo)) [lo, hi] = [bulkLo, bulkHi]
  }
  if (hi === lo) return signed ? [-0.1, 0.1] : [0, 1]
  const pad = (hi - lo) * 0.08
  return [signed ? lo - pad : lo, hi + pad]
}

/** Which edge a value beyond the axis is pinned to. */
export type Pin = 'low' | 'high' | null

export const MAP_W = 960
export const MAP_H = 480
export const MAP_M = { top: 20, right: 32, bottom: 46, left: 64 }
const PLOT = { left: MAP_M.left, right: MAP_W - MAP_M.right, top: MAP_M.top, bottom: MAP_H - MAP_M.bottom }
/** Smallest bubble that can still be seen and clicked, and the heaviest Holding's. */
export const MIN_RADIUS = 6
export const MAX_RADIUS = 26
/** How far in from the frame a pinned bubble sits. */
const PIN_INSET = 12

export interface MapPoint<R extends GradeMapRow = GradeMapRow> {
  row: R
  ticker: string
  cx: number
  cy: number
  /** Radius of the circle whose area the mark has, whatever its shape. */
  r: number
  pinX: Pin
  pinY: Pin
}

export interface MapLayout<R extends GradeMapRow = GradeMapRow> {
  x: ScaleLinear<number, number>
  y: ScaleLinear<number, number>
  /** Heaviest first: drawn in this order, light Holdings end up on top. */
  points: MapPoint<R>[]
  /** Holdings without a value on an axis, and why. */
  missing: { row: R; reasons: string[] }[]
}

/** Area proportional to Weight, between the two radii. */
export function radiusOf(weight: number | null, maxWeight: number): number {
  if (weight === null || !(weight > 0) || !(maxWeight > 0)) return MIN_RADIUS
  return Math.max(MIN_RADIUS, MAX_RADIUS * Math.sqrt(Math.min(1, weight / maxWeight)))
}

function place(scale: ScaleLinear<number, number>, value: number): { at: number; pin: Pin } {
  const [lo, hi] = scale.domain()
  const [from, to] = scale.range()
  const inward = Math.sign(to - from) * PIN_INSET
  if (value < lo) return { at: from + inward, pin: 'low' }
  if (value > hi) return { at: to - inward, pin: 'high' }
  return { at: scale(value), pin: null }
}

/**
 * Place `rows` on the two axes. `maxWeight` is the heaviest Holding's of the
 * whole Portfolio, so filtering doesn't resize the bubbles.
 */
export function layoutMap<R extends GradeMapRow>(
  rows: readonly R[],
  xAxis: MapAxis,
  yAxis: MapAxis,
  maxWeight: number,
): MapLayout<R> {
  const placed: { row: R; vx: number; vy: number }[] = []
  const missing: MapLayout<R>['missing'] = []
  for (const row of rows) {
    const vx = xAxis.value(row)
    const vy = yAxis.value(row)
    if (vx !== null && vy !== null) placed.push({ row, vx, vy })
    else missing.push({ row, reasons: [vx === null ? xAxis.missing : '', vy === null ? yAxis.missing : ''].filter(Boolean) })
  }
  const domain = (axis: MapAxis, values: number[]) => axis.domain ?? fitDomain(values, axis.signed ?? false)
  const x = scaleLinear().domain(domain(xAxis, placed.map((p) => p.vx))).range([PLOT.left, PLOT.right])
  const y = scaleLinear().domain(domain(yAxis, placed.map((p) => p.vy))).range([PLOT.bottom, PLOT.top])
  const points = placed
    .map(({ row, vx, vy }): MapPoint<R> => {
      const px = place(x, vx)
      const py = place(y, vy)
      return {
        row,
        ticker: row.holding.ticker,
        cx: px.at,
        cy: py.at,
        r: radiusOf(row.holding.weight, maxWeight),
        pinX: px.pin,
        pinY: py.pin,
      }
    })
    .sort((a, b) => b.r - a.r)
  return { x, y, points, missing }
}

export interface MapLabel {
  ticker: string
  text: string
  x: number
  y: number
  anchor: 'start' | 'middle' | 'end'
}

interface Box {
  x0: number
  x1: number
  y0: number
  y1: number
}

const overlaps = (a: Box, b: Box) => a.x0 < b.x1 && b.x0 < a.x1 && a.y0 < b.y1 && b.y0 < a.y1
/** Approximate size of the label font (GradeMap.module.css), to tell which labels collide. */
const CHAR_W = 6.6
const LINE_H = 13

/**
 * Where each label fits beside its bubble: pinned Holdings first, then the
 * heaviest. One that would cover another label is left out (hovering names it);
 * a spot clear of the other bubbles is preferred.
 */
export function placeLabels(points: readonly MapPoint[], textOf: (point: MapPoint) => string): MapLabel[] {
  const taken: Box[] = []
  const labels: MapLabel[] = []
  const bubbles = points.map((p) => ({
    ticker: p.ticker,
    box: { x0: p.cx - p.r, x1: p.cx + p.r, y0: p.cy - p.r, y1: p.cy + p.r },
  }))
  const isPinned = (p: MapPoint) => p.pinX !== null || p.pinY !== null
  const queue = [...points.filter(isPinned), ...points.filter((p) => !isPinned(p))]
  for (const p of queue) {
    const text = textOf(p)
    const w = text.length * CHAR_W
    const gap = p.r + 4
    const spots: Omit<MapLabel, 'ticker' | 'text'>[] = [
      { x: p.cx + gap, y: p.cy, anchor: 'start' },
      { x: p.cx - gap, y: p.cy, anchor: 'end' },
      { x: p.cx, y: p.cy - gap - LINE_H / 2, anchor: 'middle' },
      { x: p.cx, y: p.cy + gap + LINE_H / 2, anchor: 'middle' },
    ]
    const free = spots
      .map((spot) => {
        const x0 = spot.anchor === 'start' ? spot.x : spot.anchor === 'end' ? spot.x - w : spot.x - w / 2
        return { spot, box: { x0, x1: x0 + w, y0: spot.y - LINE_H / 2, y1: spot.y + LINE_H / 2 } }
      })
      .filter(
        ({ box }) =>
          box.x0 >= PLOT.left &&
          box.x1 <= MAP_W &&
          box.y0 >= 0 &&
          box.y1 <= PLOT.bottom &&
          !taken.some((other) => overlaps(box, other)),
      )
    const clear = free.find(({ box }) => !bubbles.some((b) => b.ticker !== p.ticker && overlaps(box, b.box)))
    const chosen = clear ?? free[0]
    if (!chosen) continue
    taken.push(chosen.box)
    labels.push({ ticker: p.ticker, text, ...chosen.spot })
  }
  return labels
}
