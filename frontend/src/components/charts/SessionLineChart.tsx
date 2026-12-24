import { useMemo, useState } from 'react'
import { line, scaleLinear } from 'd3'
import { XAxis, YAxis } from './Axes'
import { ChartTooltip, useTooltip } from './ChartTooltip'
import { swatchBackground } from './RebasedLineChart'
import styles from './charts.module.css'

const W = 720
const H = 300
const M = { top: 16, right: 24, bottom: 34, left: 48 }
const DASH = '5 3'

/** A level on one session, counted from the start (0). */
export interface SessionPoint {
  session: number
  value: number
}

export interface SessionSeries {
  key: string
  label: string
  /** Stroke colour (CSS). */
  color: string
  dashed?: boolean
  points: SessionPoint[]
}

/** "Session 12": how a session reads when its date isn't known. */
export const sessionCount = (session: number) => `Session ${session}`

/**
 * Index series (100 at the start) drawn against session counts rather than
 * dates, so a Simulation still hiding its dates can be charted: the x axis
 * reads through `sessionLabel` (a date once disclosed, else "Session n").
 * The first series is the primary (thicker) line; hovering shows every
 * series' level on that session.
 */
export function SessionLineChart({
  series,
  title,
  note,
  emptyText = 'No data to chart.',
  sessionLabel = sessionCount,
}: {
  series: SessionSeries[]
  title: string
  note?: string
  emptyText?: string
  sessionLabel?: (session: number) => string
}) {
  const { tooltip, show, hide } = useTooltip()
  const [hover, setHover] = useState<number | null>(null)
  const byKey = useMemo(
    () => series.map((s) => new Map(s.points.map((p) => [p.session, p.value]))),
    [series],
  )

  const primary = series[0]
  if (!primary || primary.points.length === 0) return <p className={styles.empty}>{emptyText}</p>

  const all = series.flatMap((s) => s.points)
  const sessions = primary.points.map((p) => p.session)
  const x0 = Math.min(...all.map((p) => p.session))
  const x1 = Math.max(...all.map((p) => p.session))
  const x = scaleLinear()
    .domain([x0, Math.max(x1, x0 + 1)])
    .range([M.left, W - M.right])
  const values = [100, ...all.map((p) => p.value)]
  const y = scaleLinear()
    .domain([Math.min(...values), Math.max(...values)])
    .nice()
    .range([H - M.bottom, M.top])
  const path = line<SessionPoint>()
    .x((d) => x(d.session))
    .y((d) => y(d.value))

  return (
    <figure className={styles.figure}>
      <p className={styles.chartTitle}>{title}</p>
      {note && <p className={styles.chartCaption}>{note}</p>}
      <div className={styles.chartFrame}>
        <svg
          className={styles.chart}
          viewBox={`0 0 ${W} ${H}`}
          preserveAspectRatio="xMidYMid meet"
          role="img"
          aria-label={`${title}: ${series.map((s) => s.label).join(', ')}`}
        >
          <line className={styles.gridLine} x1={M.left} x2={W - M.right} y1={y(100)} y2={y(100)} />
          {hover !== null && (
            <line className={styles.hoverGuide} x1={x(hover)} x2={x(hover)} y1={M.top} y2={H - M.bottom} />
          )}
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
          {hover !== null &&
            series.map((s, i) => {
              const v = byKey[i].get(hover)
              return v === undefined ? null : (
                <circle key={`dot-${s.key}`} className={styles.dotActive} cx={x(hover)} cy={y(v)} r={4} fill={s.color} />
              )
            })}
          <XAxis scale={x} top={H - M.bottom} ticks={6} format={(v) => sessionLabel(Math.round(v as number))} />
          <YAxis scale={y} left={M.left} ticks={5} format={(v) => (v as number).toFixed(0)} />
          {sessions.map((session, i) => {
            const px = x(session)
            const left = i === 0 ? M.left : (x(sessions[i - 1]) + px) / 2
            const right = i === sessions.length - 1 ? W - M.right : (px + x(sessions[i + 1])) / 2
            return (
              <rect
                key={`hit-${session}`}
                className={styles.hitArea}
                x={left}
                y={M.top}
                width={Math.max(0, right - left)}
                height={H - M.bottom - M.top}
                onMouseEnter={() => {
                  setHover(session)
                  show({
                    xPct: (px / W) * 100,
                    yPct: (y(primary.points[i].value) / H) * 100,
                    title: sessionLabel(session),
                    rows: series
                      .map((s, j) => ({ s, v: byKey[j].get(session) }))
                      .filter((r): r is { s: SessionSeries; v: number } => r.v !== undefined)
                      .map(({ s, v }) => ({ label: s.label, value: v.toFixed(1) })),
                  })
                }}
                onMouseLeave={() => {
                  setHover(null)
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
