import { describe, expect, it } from 'vitest'
import { parseDateOnly } from '../../../utils/dateOnly'
import {
  PAYOUT_SIMULATION_YEARS,
  presentValue,
  simulatePayouts,
  type PayoutSimulationInput,
} from '../payoutSimulation'

/** The example in the user's spreadsheet ("Portfolio Measurement", rows 87 to 103). */
const SHEET: PayoutSimulationInput = {
  startValue: 250_000,
  rate: 0.4,
  payoutRatio: 0.6,
  cashOutRule: 'flat',
  start: parseDateOnly('2026-12-27'),
}

const simulate = (input: Partial<PayoutSimulationInput> = {}) => simulatePayouts({ ...SHEET, ...input })

function expectClose(actual: number[], expected: number[]) {
  expect(actual).toHaveLength(expected.length)
  actual.forEach((value, i) => expect(value).toBeCloseTo(expected[i], 2))
}

describe('simulatePayouts', () => {
  it('runs ten years, each ending on the anniversary of the start', () => {
    const { years } = simulate()

    expect(years).toHaveLength(PAYOUT_SIMULATION_YEARS)
    expect(years.map((y) => y.year)).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9, 10])
    expect(years[0].endDate).toBe('2027-12-27')
    expect(years[9].endDate).toBe('2036-12-27')
  })

  it("matches the spreadsheet's block without Cash Out", () => {
    const { years, finalValueWithoutCashOut } = simulate()

    expectClose(
      years.map((y) => y.withoutCashOut.totalValue),
      [350000, 490000, 686000, 960400, 1344560, 1882384, 2635337.6, 3689472.64, 5165261.696, 7231366.3744],
    )
    expectClose(
      years.map((y) => y.withoutCashOut.gain),
      [100000, 140000, 196000, 274400, 384160, 537824, 752953.6, 1054135.04, 1475789.056, 2066104.6784],
    )
    expect(finalValueWithoutCashOut).toBeCloseTo(7231366.3744, 2)
  })

  it("matches the spreadsheet's totals with a flat Cash Out, each before its year's", () => {
    const { years } = simulate()

    expect(years.map((y) => y.withCashOut.cashOut)).toEqual(Array(10).fill(60000))
    expectClose(
      years.map((y) => y.withCashOut.totalValue),
      [350000, 406000, 484400, 594160, 747824, 962953.6, 1264135.04, 1685789.056, 2276104.6784, 3102546.54976],
    )
  })

  it('reinvests the gain minus one Cash Out, where the spreadsheet takes two from year 2 on', () => {
    const { years } = simulate()

    // The spreadsheet's "Marginal Inc pa" reads 40,000, −4,000, 18,400...
    expectClose(years.slice(0, 3).map((y) => y.withCashOut.reinvestedGain), [40000, 56000, 78400])
    expect(years[9].withCashOut.reinvestedGain).toBeCloseTo(826441.87, 1)
  })

  it("leaves the last year's Total Value less its Cash Out", () => {
    const sim = simulate()

    expect(sim.totalCashOut).toBeCloseTo(600000)
    expect(sim.finalValue).toBeCloseTo(3042546.55, 2)
    // Everything reinvested is still there.
    expect(sim.finalValue).toBeCloseTo(
      SHEET.startValue + sim.years.reduce((sum, y) => sum + y.withCashOut.reinvestedGain, 0),
    )
  })

  it("cashes out a share of each year's own gain under the share rule", () => {
    const sim = simulate({ cashOutRule: 'share' })

    // 40% of the gain reinvested compounds at 16%.
    expect(sim.years[0].withCashOut.cashOut).toBeCloseTo(60000)
    expect(sim.years[1].withCashOut.cashOut).toBeCloseTo(60000 * 1.16)
    expect(sim.years[9].withCashOut.cashOut).toBeCloseTo(60000 * 1.16 ** 9)
    expect(sim.finalValue).toBeCloseTo(250000 * 1.16 ** 10)
  })

  it.each(['flat', 'share'] as const)('matches the block without Cash Out at a Payout Ratio of 0 (%s)', (cashOutRule) => {
    const sim = simulate({ cashOutRule, payoutRatio: 0 })

    expect(sim.totalCashOut).toBe(0)
    expect(sim.finalValue).toBeCloseTo(sim.finalValueWithoutCashOut)
  })

  it.each(['flat', 'share'] as const)('keeps the investment intact at a Payout Ratio of 1 (%s)', (cashOutRule) => {
    const sim = simulate({ cashOutRule, payoutRatio: 1 })

    expectClose(sim.years.map((y) => y.withCashOut.reinvestedGain), Array(10).fill(0))
    expect(sim.finalValue).toBeCloseTo(250000)
  })

  it('reinvests exactly 0, without float residue, when the whole gain is cashed out', () => {
    const { years } = simulate({ startValue: 276142.95, rate: 0.5511, payoutRatio: 1 })

    expect(years.map((y) => y.withCashOut.reinvestedGain)).toEqual(Array(10).fill(0))
  })

  it.each(['flat', 'share'] as const)('cashes nothing out of a loss (%s)', (cashOutRule) => {
    const sim = simulate({ cashOutRule, rate: -0.1 })

    expect(sim.totalCashOut).toBe(0)
    expect(sim.years[0].withCashOut.reinvestedGain).toBeCloseTo(-25000)
    expect(sim.finalValue).toBeCloseTo(250000 * 0.9 ** 10)
  })

  it('ends a year that started on 29 February on 28 February', () => {
    const { years } = simulate({ start: parseDateOnly('2028-02-29') })

    expect(years[0].endDate).toBe('2029-02-28')
    expect(years[3].endDate).toBe('2032-02-29')
  })

  it('refuses a Payout Ratio outside 0 to 1, or a rate of -100% or below', () => {
    expect(() => simulate({ payoutRatio: 1.5 })).toThrow(RangeError)
    expect(() => simulate({ payoutRatio: -0.1 })).toThrow(RangeError)
    expect(() => simulate({ rate: -1 })).toThrow(RangeError)
  })
})

describe('presentValue', () => {
  it("matches the spreadsheet's Perpetual and Discounted PV", () => {
    expect(presentValue(100_000, 0.04).perpetual).toBeCloseTo(2_500_000)
    expect(presentValue(100_000, 0.04).discounted).toBeCloseTo(811089.578, 2)
    expect(presentValue(40_000, 0.04).perpetual).toBeCloseTo(1_000_000)
    expect(presentValue(40_000, 0.04).discounted).toBeCloseTo(324435.831, 2)
  })

  it('refuses a bond rate of 0% or below', () => {
    expect(() => presentValue(100, 0)).toThrow(RangeError)
    expect(() => presentValue(100, -0.01)).toThrow(RangeError)
  })
})
