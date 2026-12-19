import type { Lot } from '../portfolio/types'
import type { DatedClose } from '../radar/types'
import { toLocalDateIso } from '../../utils/dateOnly'
import {
  addYears,
  computeTargetPace,
  dayIso,
  isoDay,
  TARGET_PACE_SESSIONS,
  type TargetPace,
  type TargetYear,
} from './targetPace'

/**
 * A Holding's Yearly Target year (GLOSSARY.md): it runs from the Holding's
 * open date at its cost price, and on each anniversary starts again from
 * that day's close, due on the next anniversary. There is no overdue: a
 * year that ends starts the next one.
 */

/** Where a Holding's first year starts: its open date and its cost price. */
export interface HoldingBaseline {
  /** ISO date: the cost-weighted open date, where Weighted Days Open counts from. */
  openDate: string
  /** Average cost price per unit, in the instrument's currency (split-adjusted, fees excluded). */
  costPrice: number
}

/**
 * The baseline of a Holding's remaining Lots: their dates averaged by cost
 * (so today minus this date is the Weighted Days Open) and their buy prices
 * averaged by units. Null without Lots, units or cost to weigh.
 */
export function holdingBaseline(lots: readonly Lot[]): HoldingBaseline | null {
  let cost = 0
  let costDays = 0
  let units = 0
  let unitPrice = 0
  for (const lot of lots) {
    const c = lot.cost.toNumber()
    const u = lot.units.toNumber()
    cost += c
    costDays += c * isoDay(toLocalDateIso(lot.date))
    units += u
    unitPrice += u * lot.buyPrice.toNumber()
  }
  if (!(cost > 0) || !(units > 0)) return null
  return { openDate: dayIso(Math.round(costDays / cost)), costPrice: unitPrice / units }
}

/** The last close on or before `iso`, or null when the series starts after it. */
function closeOnOrBefore(closes: readonly DatedClose[], iso: string): DatedClose | null {
  let found: DatedClose | null = null
  for (const c of closes) {
    if (c.date.slice(0, 10) <= iso) found = c
    else break
  }
  return found
}

/**
 * The Holding's year on `asOf` (ISO date). Before its first anniversary:
 * from the open date at the cost price, due a year after. From then on: from
 * the latest anniversary at that day's close (the last close on or before
 * it), due on the next one. Null when the closes don't reach back to that
 * anniversary.
 */
export function holdingTargetYear(
  baseline: HoldingBaseline,
  closes: readonly DatedClose[],
  asOf: string,
): TargetYear | null {
  let years = 0
  while (addYears(baseline.openDate, years + 1) <= asOf) years++
  if (years === 0) {
    return {
      start: baseline.openDate,
      startPrice: baseline.costPrice,
      basis: 'average cost',
      deadline: addYears(baseline.openDate, 1),
    }
  }
  const anniversary = addYears(baseline.openDate, years)
  const close = closeOnOrBefore(closes, anniversary)
  if (!close) return null
  return {
    start: anniversary,
    startPrice: close.close,
    basis: 'anniversary close',
    deadline: addYears(baseline.openDate, years + 1),
  }
}

/** A Holding's Target Pace, or why it has none. */
export type HoldingTargetPace = { pace: TargetPace; reason: null } | { pace: null; reason: string }

/**
 * A Holding's Target Pace on `asOf` (ISO date) from its remaining Lots and
 * its instrument's closes (oldest first), against `yearlyTarget`.
 */
export function holdingTargetPace(
  lots: readonly Lot[],
  closes: readonly DatedClose[],
  yearlyTarget: number,
  asOf: string,
): HoldingTargetPace {
  const baseline = holdingBaseline(lots)
  if (!baseline) return { pace: null, reason: 'No Lots to anchor a target on' }
  if (closes.length === 0) return { pace: null, reason: 'No price history' }
  const year = holdingTargetYear(baseline, closes, asOf)
  if (!year) {
    return { pace: null, reason: 'The price history doesn’t reach back to the latest anniversary' }
  }
  const pace = computeTargetPace(closes, year, yearlyTarget, asOf)
  if (!pace) {
    return {
      pace: null,
      reason: `Not enough price history: Target Pace needs ${TARGET_PACE_SESSIONS.short} sessions`,
    }
  }
  return { pace, reason: null }
}
