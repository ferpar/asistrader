import { useState, type MouseEvent } from 'react'
import { line, scaleLinear } from 'd3'
import { XAxis, YAxis } from '../../components/charts/Axes'
import { ChartTooltip, useTooltip } from '../../components/charts/ChartTooltip'
import { compactMoney, fmtMoney } from '../../components/portfolio/format'
import type { PayoutSimulation } from '../../domain/portfolio/payoutSimulation'
import styles from '../../components/charts/charts.module.css'

const W = 720
const H = 300
const M = { top: 24, right: 64, bottom: 34, left: 64 }

/** One point per year end, year 0 being the start. Null: nothing to draw before year 1. */
interface Point {
  n: number
  date: string
  totalValue: number
  reinvestedGain: number | null
  cashOut: number | null
}

/** The colours of the user's spreadsheet chart. */
const SERIES = [
  { key: 'totalValue', label: 'Total Value', color: 'var(--series-2)', axis: 'left' },
  { key: 'reinvestedGain', label: 'Reinvested Gain', color: 'var(--series-3)', axis: 'left' },
  { key: 'cashOut', label: 'Cash Out', color: 'var(--series-1)', axis: 'right' },
] as const

/**
 * A Payout Simulation's ten years with Cash Out, as the user's spreadsheet
 * charts them: Total Value and Reinvested Gain on the left axis, the much
 * smaller Cash Out on the right one. Both axes put zero at the same height.
 * Hovering shows the year's figures.
 */
export function PayoutSimulationChart({
  simulation,
  startValue,
  startDate,
  currency,
}: {
  simulation: PayoutSimulation
  startValue: number
  /** Year 0, YYYY-MM-DD. */
  startDate: string
  currency: string
}) {
  const { tooltip, show, hide } = useTooltip()
  const [hoverIdx, setHoverIdx] = useState<number | null>(null)

  const data: Point[] = [
    { n: 0, date: startDate, totalValue: startValue, reinvestedGain: null, cashOut: null },
    ...simulation.years.map(({ year, endDate, withCashOut }) => ({
      n: year,
      date: endDate,
      totalValue: withCashOut.totalValue,
      reinvestedGain: withCashOut.reinvestedGain,
      cashOut: withCashOut.cashOut,
    })),
  ]
  const last = data.length - 1

  const x = scaleLinear().domain([0, last]).range([M.left, W - M.right])
  const range = [H - M.bottom, M.top]
  const pool = data.flatMap((d) => [d.totalValue, d.reinvestedGain ?? 0])
  const left = scaleLinear()
    .domain([Math.min(0, ...pool), Math.max(...pool)])
    .nice()
    .range(range)
  const maxCashOut = Math.max(...data.map((d) => d.cashOut ?? 0))
  const hasCashOut = maxCashOut > 0
  // A little headroom, so a flat Cash Out doesn't run along the chart's top edge.
  const rightTop = hasCashOut
    ? scaleLinear()
        .domain([0, maxCashOut * 1.1])
        .nice()
        .domain()[1]
    : 1
  const [leftBottom, leftTop] = left.domain()
  const right = scaleLinear()
    .domain([(leftBottom / leftTop) * rightTop, rightTop])
    .range(range)
  const scales = { left, right }

  const paths = SERIES.map((s) => ({
    ...s,
    d:
      line<Point>()
        .defined((p) => p[s.key] !== null)
        .x((p) => x(p.n))
        .y((p) => scales[s.axis](p[s.key] ?? 0))(data) ?? '',
  }))

  const onMove = (event: MouseEvent<SVGRectElement>) => {
    const box = event.currentTarget.getBoundingClientRect()
    const px = M.left + ((event.clientX - box.left) / box.width) * (W - M.left - M.right)
    const i = Math.min(last, Math.max(0, Math.round(x.invert(px))))
    if (i === hoverIdx) return
    const d = data[i]
    setHoverIdx(i)
    show({
      xPct: (x(d.n) / W) * 100,
      yPct: (left(d.totalValue) / H) * 100,
      title: `Year ${i} (${d.date})`,
      rows: SERIES.flatMap((s) => {
        const value = d[s.key]
        return value === null ? [] : [{ label: s.label, value: fmtMoney(value, currency) }]
      }),
    })
  }

  const onLeave = () => {
    setHoverIdx(null)
    hide()
  }

  const hovered = hoverIdx === null ? null : data[hoverIdx]

  return (
    <figure className={styles.figure}>
      <div className={styles.chartFrame}>
        <svg
          className={styles.chart}
          viewBox={`0 0 ${W} ${H}`}
          preserveAspectRatio="xMidYMid meet"
          role="img"
          aria-label={`Total Value, Reinvested Gain and Cash Out by year, from ${data[0].date} to ${data[last].date}`}
        >
          <line className={styles.gridLine} x1={M.left} x2={W - M.right} y1={left(0)} y2={left(0)} />
          {hovered && (
            <line className={styles.hoverGuide} x1={x(hovered.n)} x2={x(hovered.n)} y1={M.top} y2={H - M.bottom} />
          )}
          {paths.map((p) => (
            <path key={p.key} d={p.d} fill="none" stroke={p.color} strokeWidth={2} />
          ))}
          {hovered &&
            SERIES.map((s) => {
              const value = hovered[s.key]
              return value === null ? null : (
                <circle
                  key={`dot-${s.key}`}
                  className={styles.dotActive}
                  cx={x(hovered.n)}
                  cy={scales[s.axis](value)}
                  r={4}
                  fill={s.color}
                />
              )
            })}
          <XAxis scale={x} top={H - M.bottom} ticks={last} format={(v) => `Year ${v}`} />
          <YAxis scale={left} left={M.left} ticks={5} format={(v) => compactMoney(v as number, currency)} />
          {hasCashOut && (
            <>
              <YAxis
                scale={right}
                left={W - M.right}
                orient="right"
                ticks={5}
                format={(v) => compactMoney(v as number, currency)}
              />
              <text className={styles.axisLabel} x={W - 4} y={M.top - 12} textAnchor="end">
                Cash Out
              </text>
            </>
          )}
          <rect
            className={styles.hitArea}
            x={M.left}
            y={M.top}
            width={W - M.left - M.right}
            height={H - M.bottom - M.top}
            onMouseMove={onMove}
            onMouseLeave={onLeave}
          />
        </svg>
        <ChartTooltip tooltip={tooltip} />
      </div>
      <div className={styles.legend}>
        {SERIES.map((s) => (
          <span key={s.key} className={styles.legendItem}>
            <span className={styles.swatch} style={{ background: s.color }} />
            {s.label}
            {s.axis === 'right' && ' (right axis)'}
          </span>
        ))}
      </div>
    </figure>
  )
}
