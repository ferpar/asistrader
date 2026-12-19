import { Decimal } from '../shared/Decimal'
import { computeAvgChange } from '../radar/indicators'
import type { DatedClose } from '../radar/types'
import { computeDaysToTarget, type DayEstimate } from '../../utils/timelineExpectations'

/**
 * Target Pace (GLOSSARY.md): how many days ahead of or behind its Yearly
 * Target's deadline an instrument would reach the target at its recent
 * speed; or that it is receding, or has reached it. The Portfolio's
 * counterpart of a Trade's drift, which stays a Trades-only idea.
 *
 * The computation is pluggable on its year: `computeTargetPace` takes a
 * `TargetYear` (where the year starts, at what price, and when it is due)
 * from whoever owns the clock. A Holding's year runs from its cost-weighted
 * open date and re-anchors on each anniversary (`holdingTargetYear`);
 * anything not held (a Basket member, a Basket on its Basket Index, a
 * Benchmark) runs on the calendar year (`calendarTargetYear`), so they all
 * compare directly.
 *
 *   target   = year.startPrice × (1 + yearlyTarget)
 *   reached  when the last close ≥ target
 *   speeds   = average signed daily change over the last 50 and 200 sessions
 *   eta      = (target − price) / speed, in sessions, × calendar days per session
 *   margin   = days left to the deadline − eta      (positive: ahead)
 *   ahead    when every margin is above 0, behind when every one is below,
 *            on pace when they straddle 0 (rounded to whole days)
 *   receding when no speed approaches the target (every available one is
 *            flat or moving away); a speed that recedes while the other
 *            approaches is left out of the range, and flagged
 *
 * Prices are raw closes, which are split-adjusted (ADR 0002), so the target
 * is a price target: dividends don't count towards it.
 */

/** The speeds' windows, in sessions: a recent and a long one give a range. */
export const TARGET_PACE_SESSIONS = { short: 50, long: 200 } as const

/** Where a Yearly Target's year starts, from what price, and when it is due. */
export interface TargetYear {
  /** ISO date (YYYY-MM-DD) the year counts from. */
  start: string
  /** The price the target grows from. */
  startPrice: number
  /** What that price is, as a tooltip names it: "average cost", "anniversary close". */
  basis: string
  /** ISO date the target is due: the year's end. */
  deadline: string
}

export type TargetPaceState = 'ahead' | 'on-pace' | 'behind' | 'receding' | 'reached'

export const TARGET_PACE_STATES: readonly TargetPaceState[] = [
  'ahead',
  'on-pace',
  'behind',
  'receding',
  'reached',
]

export const TARGET_PACE_STATE_LABELS: Record<TargetPaceState, string> = {
  ahead: 'Ahead',
  'on-pace': 'On pace',
  behind: 'Behind',
  receding: 'Receding',
  reached: 'Reached',
}

export interface TargetPace {
  state: TargetPaceState
  year: TargetYear
  /** The Yearly Target it was measured against (0.3 = 30%). */
  yearlyTarget: number
  targetPrice: number
  /** The last close. */
  price: number
  /** ISO date of the last close. */
  priceDate: string
  /** Calendar days from the as-of day to the deadline. */
  daysLeft: number
  /** Calendar days to the target at the 50-session speed: 'receding' when it doesn't approach, null without the speed (or once reached). */
  eta50: DayEstimate | null
  /** The same at the 200-session speed. */
  eta200: DayEstimate | null
  /** Rounded days ahead of the deadline (behind is negative), low and high end; null unless ahead, on pace or behind. */
  lo: number | null
  hi: number | null
}

const DAY_MS = 86_400_000

/** Days since the epoch of an ISO date (YYYY-MM-DD), timezone-free. */
export function isoDay(iso: string): number {
  const [y, m, d] = iso.slice(0, 10).split('-').map(Number)
  return Date.UTC(y, m - 1, d) / DAY_MS
}

/** The ISO date of a day number from `isoDay`. */
export function dayIso(day: number): string {
  return new Date(day * DAY_MS).toISOString().slice(0, 10)
}

/** `iso` plus `years` calendar years; a 29 February lands on 28 February in a common year. */
export function addYears(iso: string, years: number): string {
  const [y, m, d] = iso.slice(0, 10).split('-').map(Number)
  const year = y + years
  const lastDay = new Date(Date.UTC(year, m, 0)).getUTCDate()
  return dayIso(Date.UTC(year, m - 1, Math.min(d, lastDay)) / DAY_MS)
}

/**
 * Average signed daily change over the last `sessions` sessions; null unless
 * the closes cover the whole window, so a short history doesn't pass for a
 * long-run speed.
 */
function speedOver(closes: number[], sessions: number): number | null {
  if (closes.length < sessions + 1) return null
  return computeAvgChange(closes, sessions).abs
}

/**
 * Calendar days per session over the last `sessions` sessions (≈1.45 for a
 * stock market, 1 for a market open every day), to turn sessions into days.
 */
function daysPerSession(closes: readonly DatedClose[], sessions: number): number | null {
  const k = Math.min(sessions, closes.length - 1)
  if (k < 1) return null
  const last = closes[closes.length - 1].date
  const first = closes[closes.length - 1 - k].date
  return (isoDay(last) - isoDay(first)) / k
}

/** Calendar days to the target at one speed; a flat speed doesn't approach it. */
function etaDays(
  price: number,
  target: number,
  speed: number | null,
  perSession: number,
): DayEstimate | null {
  if (speed === null) return null
  if (speed === 0) return 'receding'
  const sessions = computeDaysToTarget(Decimal.from(price), Decimal.from(target), speed)
  return typeof sessions === 'number' ? sessions * perSession : sessions
}

/**
 * Target Pace on `asOf` (ISO date) for a close series (oldest first) against
 * `yearlyTarget` (a fraction) over `year`. Null when it can't be told: no
 * closes, no usable start price or target, or too little history for either
 * speed (a reached target needs no speed).
 */
export function computeTargetPace(
  closes: readonly DatedClose[],
  year: TargetYear,
  yearlyTarget: number,
  asOf: string,
): TargetPace | null {
  if (closes.length === 0 || !(year.startPrice > 0) || !(yearlyTarget > 0)) return null
  const last = closes[closes.length - 1]
  const targetPrice = year.startPrice * (1 + yearlyTarget)
  const base = {
    year,
    yearlyTarget,
    targetPrice,
    price: last.close,
    priceDate: last.date.slice(0, 10),
    daysLeft: isoDay(year.deadline) - isoDay(asOf),
  }
  if (last.close >= targetPrice) {
    return { ...base, state: 'reached', eta50: null, eta200: null, lo: null, hi: null }
  }

  const values = closes.map((c) => c.close)
  const perSession = daysPerSession(closes, TARGET_PACE_SESSIONS.long)
  if (perSession === null) return null
  const eta50 = etaDays(last.close, targetPrice, speedOver(values, TARGET_PACE_SESSIONS.short), perSession)
  const eta200 = etaDays(last.close, targetPrice, speedOver(values, TARGET_PACE_SESSIONS.long), perSession)
  if (eta50 === null && eta200 === null) return null

  const margins = [eta50, eta200]
    .filter((eta): eta is number => typeof eta === 'number')
    .map((eta) => base.daysLeft - eta)
  if (margins.length === 0) {
    return { ...base, state: 'receding', eta50, eta200, lo: null, hi: null }
  }
  const lo = Math.round(Math.min(...margins))
  const hi = Math.round(Math.max(...margins))
  const state: TargetPaceState = lo > 0 ? 'ahead' : hi < 0 ? 'behind' : 'on-pace'
  return { ...base, state, eta50, eta200, lo, hi }
}

/** A Target Pace, or why there is none. */
export type TargetPaceOrReason = { pace: TargetPace; reason: null } | { pace: null; reason: string }

/** `computeTargetPace` with a reason when the history is too short for it. */
export function targetPaceOrReason(
  closes: readonly DatedClose[],
  year: TargetYear,
  yearlyTarget: number,
  asOf: string,
): TargetPaceOrReason {
  const pace = computeTargetPace(closes, year, yearlyTarget, asOf)
  if (!pace) {
    return {
      pace: null,
      reason: `Not enough price history: Target Pace needs ${TARGET_PACE_SESSIONS.short} sessions`,
    }
  }
  return { pace, reason: null }
}

/** Whether one speed recedes while the range comes from the other. */
export function hasRecedingSpeed(pace: TargetPace): boolean {
  return (
    pace.lo !== null && (pace.eta50 === 'receding' || pace.eta200 === 'receding')
  )
}

/**
 * Target Pace as a cell reads it: "ahead 20–60d", "on pace", "behind 10–40d",
 * "receding", "reached"; "↘" marks a range one of whose speeds recedes.
 */
export function formatTargetPace(pace: TargetPace): string {
  if (pace.state === 'reached') return 'reached'
  if (pace.state === 'receding') return 'receding'
  const mark = hasRecedingSpeed(pace) ? ' ↘' : ''
  if (pace.state === 'on-pace' || pace.lo === null || pace.hi === null) return `on pace${mark}`
  const a = Math.abs(pace.lo)
  const b = Math.abs(pace.hi)
  const small = Math.min(a, b)
  const big = Math.max(a, b)
  const days = small === big ? `${big}d` : `${small}–${big}d`
  return `${pace.state} ${days}${mark}`
}

/**
 * The value Target Pace sorts by: days ahead of the deadline (the middle of
 * the range; behind is negative), with reached above every ahead and
 * receding below every behind. Null when there is no Target Pace.
 */
export function targetPaceSortValue(pace: TargetPace | null): number | null {
  if (!pace) return null
  if (pace.state === 'reached') return Number.POSITIVE_INFINITY
  if (pace.state === 'receding') return Number.NEGATIVE_INFINITY
  if (pace.lo === null || pace.hi === null) return null
  return (pace.lo + pace.hi) / 2
}
