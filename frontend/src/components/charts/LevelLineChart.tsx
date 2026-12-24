import { useMemo, useState, type ReactNode } from 'react'
import { extent, line, scaleLinear, scaleTime } from 'd3'
import { XAxis, YAxis } from './Axes'
import { ChartTooltip, useTooltip } from './ChartTooltip'
import styles from './charts.module.css'

const W = 720
const H = 300
const M = { top: 16, right: 24, bottom: 34, left: 48 }
const DASH = '5 3'

/**
 * A level on the x axis: `x` a timestamp (ms, on a time axis) or a count
 * (sessions, on a linear axis); `label` names it in the tooltip.
 */
export interface LinePoint {
  x: number
  value: number
  label: string
}

/** One level series to draw; the first one is the primary (thicker) line. */
export interface LineSeries {
  key: string
  label: string
  /** Stroke colour (CSS). Follows the entity, not its position in the list. */
  color: string
  /** Draw dashed, to tell a kind of overlay (Baskets) from another (benchmarks). */
  dashed?: boolean
  points: LinePoint[]
}

/** A legend / chip swatch background matching a series' stroke. */
export function swatchBackground(color: string, dashed = false): string {
  return dashed ? `repeating-linear-gradient(90deg, ${color} 0 4px, transparent 4px 6px)` : color
}

/** The series' last point at or before `x` (carried forward over its gaps). */
function valueAt(points: LinePoint[], x: number): number | null {
  let found: number | null = null
  for (const p of points) {
    if (p.x > x) break
    found = p.value
  }
  return found
}

/**
 * Level series (an index and what it is compared against, all on one scale
 * where 100 is the start) drawn on one axis, against time (`xScale: 'time'`,
 * `x` in ms) or a count such as sessions (`'linear'`). Hovering shows every
 * series' level at that point. Charts that rebase, like `RebasedLineChart`,
 * do so before handing their series here.
 */
export function LevelLineChart({
  series,
  title,
  caption,
  emptyText = 'No data to chart.',
  xScale,
  xTicks,
  formatX,
}: {
  series: LineSeries[]
  title: string
  caption?: ReactNode
  emptyText?: string
  xScale: 'time' | 'linear'
  xTicks: number
  /** An x axis tick's label, from its x. */
  formatX: (x: number) => string
}) {
  const { tooltip, show, hide } = useTooltip()
  const [hoverIdx, setHoverIdx] = useState<number | null>(null)
  const tickFormat = useMemo(() => (v: Date | number | { valueOf(): number }) => formatX(+v), [formatX])

  const primary = series[0]
  if (!primary || primary.points.length === 0) return <p className={styles.empty}>{emptyText}</p>

  const anchors = primary.points
  const all = series.flatMap((s) => s.points)
  const [x0, x1] = extent(all, (d) => d.x) as [number, number]
  const x =
    xScale === 'time'
      ? scaleTime()
          .domain([new Date(x0), new Date(x1)])
          .range([M.left, W - M.right])
      : scaleLinear()
          .domain([x0, x1 > x0 ? x1 : x0 + 1])
          .range([M.left, W - M.right])
  const px = (v: number) => x(v) as number
  const values = [100, ...all.map((d) => d.value)]
  const y = scaleLinear()
    .domain([Math.min(...values), Math.max(...values)])
    .nice()
    .range([H - M.bottom, M.top])
  const path = line<LinePoint>()
    .x((d) => px(d.x))
    .y((d) => y(d.value))

  return (
    <figure className={styles.figure}>
      <p className={styles.chartTitle}>{title}</p>
      {caption && <p className={styles.chartCaption}>{caption}</p>}
      <div className={styles.chartFrame}>
        <svg
          className={styles.chart}
          viewBox={`0 0 ${W} ${H}`}
          preserveAspectRatio="xMidYMid meet"
          role="img"
          aria-label={`${title}: ${series.map((s) => s.label).join(', ')}`}
        >
          <line className={styles.gridLine} x1={M.left} x2={W - M.right} y1={y(100)} y2={y(100)} />
          {hoverIdx !== null && (
            <line
              className={styles.hoverGuide}
              x1={px(anchors[hoverIdx].x)}
              x2={px(anchors[hoverIdx].x)}
              y1={M.top}
              y2={H - M.bottom}
            />
          )}
          {/* Overlays first so the primary line sits on top. */}
          {series
            .slice(1)
            .reverse()
            .map((s) => (
              <path
                key={s.key}
                d={path(s.points) ?? ''}
                fill="none"
                stroke={s.color}
                strokeWidth={1.5}
                strokeDasharray={s.dashed ? DASH : undefined}
              />
            ))}
          <path d={path(primary.points) ?? ''} fill="none" stroke={primary.color} strokeWidth={2} />
          {hoverIdx !== null &&
            series.map((s) => {
              const v = valueAt(s.points, anchors[hoverIdx].x)
              return v === null ? null : (
                <circle
                  key={`dot-${s.key}`}
                  className={styles.dotActive}
                  cx={px(anchors[hoverIdx].x)}
                  cy={y(v)}
                  r={4}
                  fill={s.color}
                />
              )
            })}
          <XAxis scale={x} top={H - M.bottom} ticks={xTicks} format={tickFormat} />
          <YAxis scale={y} left={M.left} ticks={5} format={(v) => (v as number).toFixed(0)} />
          {anchors.map((d, i) => {
            const cx = px(d.x)
            const left = i === 0 ? M.left : (px(anchors[i - 1].x) + cx) / 2
            const right = i === anchors.length - 1 ? W - M.right : (cx + px(anchors[i + 1].x)) / 2
            return (
              <rect
                key={`hit-${d.x}`}
                className={styles.hitArea}
                x={left}
                y={M.top}
                width={Math.max(0, right - left)}
                height={H - M.bottom - M.top}
                onMouseEnter={() => {
                  setHoverIdx(i)
                  show({
                    xPct: (cx / W) * 100,
                    yPct: (y(d.value) / H) * 100,
                    title: d.label,
                    rows: series
                      .map((s) => ({ s, v: valueAt(s.points, d.x) }))
                      .filter((r): r is { s: LineSeries; v: number } => r.v !== null)
                      .map(({ s, v }) => ({ label: s.label, value: v.toFixed(1) })),
                  })
                }}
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
      {series.length > 1 && (
        <div className={styles.legend}>
          {series.map((s) => (
            <span key={s.key} className={styles.legendItem}>
              <span className={styles.swatch} style={{ background: swatchBackground(s.color, s.dashed) }} />
              {s.label}
            </span>
          ))}
        </div>
      )}
    </figure>
  )
}
