import {
  formatTargetPace,
  TARGET_PACE_SESSIONS,
  TARGET_PACE_STATE_LABELS,
  type TargetPace,
  type TargetPaceState,
} from '../../domain/targetPace/targetPace'
import type { DayEstimate } from '../../utils/timelineExpectations'
import { fmtPct } from '../portfolio/format'
import type { ChoiceField } from './rowFilters'

/**
 * The Target Pace column, for any table whose rows carry a Target Pace (the
 * Holdings on their anniversary year; Basket members, Baskets and Benchmarks
 * on the calendar year): its sort key, header, "is one of" filter on its
 * state, and how a value reads on hover. A table supplies each row's
 * `TargetPace`; how its year is anchored is the table's business.
 */

export const TARGET_PACE_KEY = 'targetPace'
export const TARGET_PACE_LABEL = 'Target Pace'
export const TARGET_PACE_TITLE =
  'Target Pace: days ahead of or behind the Yearly Target’s deadline at the 50- and 200-session speeds, or receding / reached. Sorts by days ahead (behind is negative), reached above all, receding below all. Hover a value for its target'

/** The header's title on a table measured on the calendar year. */
export const CALENDAR_TARGET_PACE_TITLE = `${TARGET_PACE_TITLE}. The year is the calendar year: the target grows from the year’s first close and is due on 31 December`

/** The Target Pace state as an "is one of" filter, reading each row's Target Pace. */
export function targetPaceChoiceField<R>(paceOf: (row: R) => TargetPace | null): ChoiceField<R> {
  return {
    key: TARGET_PACE_KEY,
    label: TARGET_PACE_LABEL,
    values: (row) => {
      const pace = paceOf(row)
      return pace ? [pace.state] : []
    },
    labelOf: (state) => TARGET_PACE_STATE_LABELS[state as TargetPaceState] ?? state,
  }
}

const fmtTargetPrice = (price: number) => price.toLocaleString('en-US', { maximumFractionDigits: 4 })

function fmtEta(eta: DayEstimate | null): string {
  if (eta === null) return 'not enough history'
  if (eta === 'receding') return 'receding'
  return `${Math.round(eta)}d`
}

/** Target Pace as its tooltip reads it: the target, the price, and each speed's estimate. */
export function targetPaceTooltip(pace: TargetPace): string {
  const { year } = pace
  const lines = [
    formatTargetPace(pace),
    `Target ${fmtTargetPrice(pace.targetPrice)} by ${year.deadline}: +${fmtPct(pace.yearlyTarget, 1)} on the ${year.basis} ${fmtTargetPrice(year.startPrice)} (${year.start})`,
    `Last close ${fmtTargetPrice(pace.price)} (${pace.priceDate}), ${pace.daysLeft}d left`,
  ]
  if (pace.lo !== null && pace.hi !== null) {
    lines.push(`Days ahead of the deadline: ${pace.lo} to ${pace.hi}`)
  }
  if (pace.state !== 'reached') {
    lines.push(
      `At the ${TARGET_PACE_SESSIONS.short}-session speed: ${fmtEta(pace.eta50)}`,
      `At the ${TARGET_PACE_SESSIONS.long}-session speed: ${fmtEta(pace.eta200)}`,
    )
  }
  return lines.join('\n')
}
