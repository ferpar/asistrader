import { useMemo } from 'react'
import { timeFormat } from 'd3'
import { LevelLineChart, swatchBackground, type LineSeries } from './LevelLineChart'
import { rebaseToCommonStart, type LevelPoint } from '../../domain/shared/rebase'

export { swatchBackground }

const fmtTick = timeFormat('%b %y')
const formatX = (x: number) => fmtTick(new Date(x))

/** One level series to draw; the first one is the primary (thicker) line. */
export interface LevelSeries {
  key: string
  label: string
  /** Stroke colour (CSS). Follows the entity, not its position in the list. */
  color: string
  /** Draw dashed, to tell a kind of overlay (Baskets) from another (benchmarks). */
  dashed?: boolean
  points: LevelPoint[]
}

/**
 * Several dated level series (an index and the benchmarks it is compared
 * against) rebased to 100 at their common start and drawn on one time axis
 * (`LevelLineChart`). Hovering shows every series' rebased level on that day.
 */
export function RebasedLineChart({
  series,
  title,
  emptyText = 'No data to chart.',
  note,
}: {
  series: LevelSeries[]
  title: string
  emptyText?: string
  /** What the primary series measures, shown before the rebasing note. */
  note?: string
}) {
  const plotted = useMemo<LineSeries[]>(() => {
    const rebased = rebaseToCommonStart(series.map((s) => s.points))
    return series.map((s, i) => ({
      key: s.key,
      label: s.label,
      color: s.color,
      dashed: s.dashed,
      points: rebased[i].map((p) => ({ x: new Date(p.date).getTime(), value: p.value, label: p.date })),
    }))
  }, [series])

  const start = plotted[0]?.points[0]?.label
  return (
    <LevelLineChart
      series={plotted}
      title={title}
      emptyText={emptyText}
      xScale="time"
      xTicks={7}
      formatX={formatX}
      caption={
        start && (
          <>
            {note && <>{note} </>}
            Rebased to 100 on {start}, the first day every series has data.
          </>
        )
      }
    />
  )
}
