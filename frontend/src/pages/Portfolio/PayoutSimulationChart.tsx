import { useState, type MouseEvent } from 'react'
import { line, scaleLinear } from 'd3'
import { XAxis, YAxis } from '../../components/charts/Axes'
import { ChartTooltip, useTooltip } from '../../components/charts/ChartTooltip'
import { swatchBackground } from '../../components/charts/RebasedLineChart'
import { fmtMoney } from '../../components/portfolio/format'
import type { PayoutSimulation } from '../../domain/portfolio/payoutSimulation'
import styles from '../../components/charts/charts.module.css'
import { compactMoney } from './MoneyChart'

const W = 720
const H = 280
const M = { top: 16, right: 24, bottom: 34, left: 64 }
const DASH = '5 3'

/** One point per year end, year 0 being today. */
interface Point {
  n: number
  date: string
  withPayouts: number
  withoutPayouts: number
  cumulativePayout: number
  payout: number
}

const SERIES = [
  { key: 'withPayouts', label: 'With Payouts', color: 'var(--series-1)', width: 2, dashed: false },
  { key: 'withoutPayouts', label: 'Without Payouts', color: 'var(--series-2)', width: 1.5, dashed: true },
  { key: 'cumulativePayout', label: 'Payouts to date', color: 'var(--series-3)', width: 1.5, dashed: false },
] as const

/**
 * A Payout Simulation's ten years: the value with Payouts against the value
 * without them (dashed), and the Payouts accumulated so far, all in the
 * Portfolio's currency. Hovering shows the year's figures.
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
    { n: 0, date: startDate, withPayouts: startValue, withoutPayouts: startValue, cumulativePayout: 0, payout: 0 },
    ...simulation.years.map((y) => ({
      n: y.year,
      date: y.endDate,
      withPayouts: y.endValue,
      withoutPayouts: y.endValueWithoutPayouts,
      cumulativePayout: y.cumulativePayout,
      payout: y.payout,
    })),
  ]
  const last = data.length - 1
  const startYear = Number(startDate.slice(0, 4))

  const x = scaleLinear().domain([0, last]).range([M.left, W - M.right])
  const pool = [0, ...data.flatMap((d) => SERIES.map((s) => d[s.key]))]
  const y = scaleLinear()
    .domain([Math.min(...pool), Math.max(...pool)])
    .nice()
    .range([H - M.bottom, M.top])

  const paths = SERIES.map((s) => ({
    ...s,
    d:
      line<Point>()
        .x((p) => x(p.n))
        .y((p) => y(p[s.key]))(data) ?? '',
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
      yPct: (y(d.withPayouts) / H) * 100,
      title: i === 0 ? `Today (${d.date})` : `Year ${i} (${d.date})`,
      rows: [
        ...SERIES.map((s) => ({ label: s.label, value: fmtMoney(d[s.key], currency) })),
        ...(i === 0 ? [] : [{ label: "This year's Payout", value: fmtMoney(d.payout, currency) }]),
      ],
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
          aria-label={`Value with and without Payouts, and Payouts to date, from ${data[0].date} to ${data[last].date}`}
        >
          <line className={styles.gridLine} x1={M.left} x2={W - M.right} y1={y(0)} y2={y(0)} />
          {hovered && (
            <line className={styles.hoverGuide} x1={x(hovered.n)} x2={x(hovered.n)} y1={M.top} y2={H - M.bottom} />
          )}
          {/* Drawn in reverse so the value with Payouts sits on top. */}
          {[...paths].reverse().map((p) => (
            <path
              key={p.key}
              d={p.d}
              fill="none"
              stroke={p.color}
              strokeWidth={p.width}
              strokeDasharray={p.dashed ? DASH : undefined}
            />
          ))}
          {hovered &&
            SERIES.map((s) => (
              <circle
                key={`dot-${s.key}`}
                className={styles.dotActive}
                cx={x(hovered.n)}
                cy={y(hovered[s.key])}
                r={4}
                fill={s.color}
              />
            ))}
          <XAxis scale={x} top={H - M.bottom} ticks={last} format={(v) => String(startYear + Number(v))} />
          <YAxis scale={y} left={M.left} ticks={5} format={(v) => compactMoney(v as number, currency)} />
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
            <span className={styles.swatch} style={{ background: swatchBackground(s.color, s.dashed) }} />
            {s.label}
          </span>
        ))}
      </div>
    </figure>
  )
}
