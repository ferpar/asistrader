import { describe, expect, it } from 'vitest'
import { parseDateOnly } from '../../../utils/dateOnly'
import { PAYOUT_SIMULATION_YEARS, simulatePayouts } from '../payoutSimulation'

const start = parseDateOnly('2026-12-27')

describe('simulatePayouts', () => {
  it('runs ten years, each ending on the anniversary of the start', () => {
    const sim = simulatePayouts({ startValue: 1000, rate: 0.1, payoutRatio: 0.5, start })

    expect(sim.years).toHaveLength(PAYOUT_SIMULATION_YEARS)
    expect(sim.years.map((y) => y.year)).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9, 10])
    expect(sim.years[0].endDate).toBe('2027-12-27')
    expect(sim.years[9].endDate).toBe('2036-12-27')
  })

  it('pays out the Payout Ratio of each year\'s Gain and reinvests the rest', () => {
    const sim = simulatePayouts({ startValue: 1000, rate: 0.1, payoutRatio: 0.5, start })
    const [y1, y2] = sim.years

    expect(y1.startValue).toBe(1000)
    expect(y1.gain).toBeCloseTo(100)
    expect(y1.payout).toBeCloseTo(50)
    expect(y1.endValue).toBeCloseTo(1050)
    expect(y2.startValue).toBeCloseTo(1050)
    expect(y2.gain).toBeCloseTo(105)
    expect(y2.payout).toBeCloseTo(52.5)
    expect(y2.endValue).toBeCloseTo(1102.5)
    expect(y2.cumulativePayout).toBeCloseTo(102.5)
  })

  it('compounds the comparison without Payouts at the full rate', () => {
    const sim = simulatePayouts({ startValue: 1000, rate: 0.1, payoutRatio: 0.5, start })

    expect(sim.years[0].endValueWithoutPayouts).toBeCloseTo(1100)
    expect(sim.years[1].endValueWithoutPayouts).toBeCloseTo(1210)
    expect(sim.finalValueWithoutPayouts).toBeCloseTo(1000 * 1.1 ** 10)
  })

  it('totals the Payouts, the final value and what the Payouts cost', () => {
    const sim = simulatePayouts({ startValue: 1000, rate: 0.1, payoutRatio: 0.5, start })

    // Paying out half the Gain compounds the rest at half the rate.
    expect(sim.finalValue).toBeCloseTo(1000 * 1.05 ** 10)
    expect(sim.totalPayout).toBeCloseTo(sim.years.reduce((sum, y) => sum + y.payout, 0))
    expect(sim.totalPayout).toBeCloseTo(sim.years[9].cumulativePayout)
    expect(sim.payoutCost).toBeCloseTo(sim.finalValueWithoutPayouts - sim.finalValue)
  })

  it('matches the comparison when the Payout Ratio is 0', () => {
    const sim = simulatePayouts({ startValue: 1000, rate: 0.1, payoutRatio: 0, start })

    expect(sim.totalPayout).toBe(0)
    expect(sim.finalValue).toBeCloseTo(sim.finalValueWithoutPayouts)
    expect(sim.payoutCost).toBeCloseTo(0)
  })

  it('pays out the whole Gain and keeps the value flat when the Payout Ratio is 1', () => {
    const sim = simulatePayouts({ startValue: 1000, rate: 0.1, payoutRatio: 1, start })

    expect(sim.years.every((y) => Math.abs(y.endValue - 1000) < 1e-9)).toBe(true)
    expect(sim.totalPayout).toBeCloseTo(1000)
  })

  it('pays nothing in a year without Gain, and the loss stays in the value', () => {
    const sim = simulatePayouts({ startValue: 1000, rate: -0.1, payoutRatio: 0.5, start })

    expect(sim.years.every((y) => y.payout === 0)).toBe(true)
    expect(sim.years[0].gain).toBeCloseTo(-100)
    expect(sim.years[0].endValue).toBeCloseTo(900)
    expect(sim.finalValue).toBeCloseTo(sim.finalValueWithoutPayouts)
  })

  it('ends a year that started on 29 February on 28 February', () => {
    const sim = simulatePayouts({ startValue: 1000, rate: 0.1, payoutRatio: 0.5, start: parseDateOnly('2028-02-29') })

    expect(sim.years[0].endDate).toBe('2029-02-28')
    expect(sim.years[3].endDate).toBe('2032-02-29')
  })

  it('refuses a Payout Ratio outside 0 to 1, or a rate of -100% or below', () => {
    expect(() => simulatePayouts({ startValue: 1000, rate: 0.1, payoutRatio: 1.5, start })).toThrow(RangeError)
    expect(() => simulatePayouts({ startValue: 1000, rate: 0.1, payoutRatio: -0.1, start })).toThrow(RangeError)
    expect(() => simulatePayouts({ startValue: 1000, rate: -1, payoutRatio: 0.5, start })).toThrow(RangeError)
  })
})
