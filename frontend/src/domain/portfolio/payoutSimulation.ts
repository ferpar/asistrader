/**
 * Payout Simulation: an amount compounded yearly at a constant rate for ten
 * years with a Cash Out each year, side by side with the same compounding
 * without one, as in the user's spreadsheet. A year's Total Value is stated
 * before its Cash Out, which leaves before the next year starts compounding.
 * A what-if: nominal money, no taxes, inflation or fees, and nothing is stored
 * or changes the Portfolio.
 *
 * Plain numbers rather than Decimal: a projection at a constant rate is an
 * estimate, shown rounded to whole units, not a ledger to reconcile.
 */

import { toLocalDateIso } from '../../utils/dateOnly'

export const PAYOUT_SIMULATION_YEARS = 10

/**
 * `flat`: the Payout Ratio of the first year's Gain, the same every year.
 * `share`: the Payout Ratio of each year's own Gain.
 */
export const CASH_OUT_RULES = ['flat', 'share'] as const
export type CashOutRule = (typeof CASH_OUT_RULES)[number]

export interface PayoutYear {
  /** 1 to PAYOUT_SIMULATION_YEARS. */
  year: number
  /** The year's last day, YYYY-MM-DD: the start's anniversary. */
  endDate: string
  withoutCashOut: {
    totalValue: number
    /** The year's Gain; negative in a losing year. */
    gain: number
  }
  withCashOut: {
    /** Before this year's Cash Out, after every earlier one. */
    totalValue: number
    gain: number
    cashOut: number
    /** gain − cashOut. */
    reinvestedGain: number
  }
}

export interface PayoutSimulation {
  years: PayoutYear[]
  totalCashOut: number
  /** What is left once the last year's Cash Out has left too. */
  finalValue: number
  finalValueWithoutCashOut: number
}

export interface PayoutSimulationInput {
  /** Year 0's value. */
  startValue: number
  /** Yearly compounding rate as a fraction (0.12 = 12%); above −1. */
  rate: number
  /** Share of a year's Gain cashed out, 0 to 1. */
  payoutRatio: number
  cashOutRule: CashOutRule
  /** The day the simulation starts; each year ends on its anniversary. */
  start: Date
}

export function simulatePayouts({
  startValue,
  rate,
  payoutRatio,
  cashOutRule,
  start,
}: PayoutSimulationInput): PayoutSimulation {
  if (!(payoutRatio >= 0 && payoutRatio <= 1)) throw new RangeError(`Payout Ratio must be 0 to 1, got ${payoutRatio}`)
  if (!(rate > -1)) throw new RangeError(`Rate must be above -100%, got ${rate}`)

  // Nothing is cashed out of a loss.
  const cashOutOf = (gain: number) => (gain > 0 ? gain * payoutRatio : 0)
  const flatCashOut = cashOutOf(startValue * rate)

  const years: PayoutYear[] = []
  let untouched = startValue
  let value = startValue
  let totalCashOut = 0
  for (let year = 1; year <= PAYOUT_SIMULATION_YEARS; year++) {
    const untouchedGain = untouched * rate
    untouched += untouchedGain
    const gain = value * rate
    const cashOut = cashOutRule === 'flat' ? flatCashOut : cashOutOf(gain)
    const totalValue = value + gain
    // Cashing out the whole gain leaves exactly 0, not a float residue that would show as "-$0".
    const kept = gain - cashOut
    const reinvestedGain = Math.abs(kept) < value * 1e-9 ? 0 : kept
    years.push({
      year,
      endDate: anniversary(start, year),
      withoutCashOut: { totalValue: untouched, gain: untouchedGain },
      withCashOut: { totalValue, gain, cashOut, reinvestedGain },
    })
    totalCashOut += cashOut
    value += reinvestedGain
  }

  return { years, totalCashOut, finalValue: value, finalValueWithoutCashOut: untouched }
}

export interface IncomeValue {
  /** The income received for ever. */
  perpetual: number
  /** The income received at the end of each of the simulation's years. */
  discounted: number
}

/** Present value of a constant yearly income, discounted at a bond's yearly rate (a fraction above 0). */
export function presentValue(yearlyIncome: number, bondRate: number): IncomeValue {
  if (!(bondRate > 0)) throw new RangeError(`Bond rate must be above 0%, got ${bondRate}`)
  const perpetual = yearlyIncome / bondRate
  return { perpetual, discounted: perpetual * (1 - (1 + bondRate) ** -PAYOUT_SIMULATION_YEARS) }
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
