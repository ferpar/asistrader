/**
 * Payout Simulation: a Portfolio's Total Value compounded yearly at a
 * constant rate for ten years, with the Payout Ratio of each year's Gain
 * taken out at the year's end and the rest reinvested, side by side with the
 * same compounding without Payouts. A what-if: nominal money, no taxes,
 * inflation or fees, and nothing is stored or changes the Portfolio.
 *
 * Plain numbers rather than Decimal: a projection at a constant rate is an
 * estimate, shown rounded to whole units, not a ledger to reconcile.
 */

import { toLocalDateIso } from '../../utils/dateOnly'

export const PAYOUT_SIMULATION_YEARS = 10

export interface PayoutYear {
  /** 1 to PAYOUT_SIMULATION_YEARS. */
  year: number
  /** The year's last day, YYYY-MM-DD: the start's anniversary. */
  endDate: string
  startValue: number
  /** startValue × rate; negative in a losing year. */
  gain: number
  /** Payout Ratio × gain, or 0 when there is no gain. */
  payout: number
  /** startValue + gain − payout. */
  endValue: number
  /** Payouts of this year and every earlier one. */
  cumulativePayout: number
  /** The value at the year's end had nothing ever been paid out. */
  endValueWithoutPayouts: number
}

export interface PayoutSimulation {
  years: PayoutYear[]
  totalPayout: number
  finalValue: number
  finalValueWithoutPayouts: number
  /** What the Payouts cost in final value: finalValueWithoutPayouts − finalValue. */
  payoutCost: number
}

export interface PayoutSimulationInput {
  /** Year 0's value: the Portfolio's Total Value today. */
  startValue: number
  /** Yearly compounding rate as a fraction (0.12 = 12%); above −1. */
  rate: number
  /** Share of each year's Gain paid out, 0 to 1. */
  payoutRatio: number
  /** The day the simulation starts; each year ends on its anniversary. */
  start: Date
}

export function simulatePayouts({ startValue, rate, payoutRatio, start }: PayoutSimulationInput): PayoutSimulation {
  if (!(payoutRatio >= 0 && payoutRatio <= 1)) throw new RangeError(`Payout Ratio must be 0 to 1, got ${payoutRatio}`)
  if (!(rate > -1)) throw new RangeError(`Rate must be above -100%, got ${rate}`)

  const years: PayoutYear[] = []
  let value = startValue
  let withoutPayouts = startValue
  let cumulativePayout = 0
  for (let year = 1; year <= PAYOUT_SIMULATION_YEARS; year++) {
    const gain = value * rate
    const payout = gain > 0 ? gain * payoutRatio : 0
    const endValue = value + gain - payout
    cumulativePayout += payout
    withoutPayouts *= 1 + rate
    years.push({
      year,
      endDate: anniversary(start, year),
      startValue: value,
      gain,
      payout,
      endValue,
      cumulativePayout,
      endValueWithoutPayouts: withoutPayouts,
    })
    value = endValue
  }

  return {
    years,
    totalPayout: cumulativePayout,
    finalValue: value,
    finalValueWithoutPayouts: withoutPayouts,
    payoutCost: withoutPayouts - value,
  }
}

/**
 * The start's n-th anniversary as YYYY-MM-DD, read in local time like every
 * date-only Date in the app (see `parseDateOnly`); 29 February falls back to
 * the 28th.
 */
function anniversary(start: Date, n: number): string {
  const y = start.getFullYear() + n
  const m = start.getMonth()
  const daysInMonth = new Date(y, m + 1, 0).getDate()
  const d = Math.min(start.getDate(), daysInMonth)
  return toLocalDateIso(new Date(y, m, d))
}
