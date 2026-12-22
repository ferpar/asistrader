import { describe, expect, it } from 'vitest'
import { priceOutside, sessionIsEarlier, unitsForAmount } from '../priceCheck'
import type { SessionPrices } from '../types'

const day = (iso: string) => new Date(`${iso}T00:00:00`)
// AMD on Friday 2026-01-30.
const friday: SessionPrices = { date: day('2026-01-30'), close: 236.73, low: 234.55, high: 245.24 }
const saturday = day('2026-01-31')
const today = day('2026-12-22')

describe('priceOutside', () => {
  it('is null inside the range', () => {
    expect(priceOutside(240, friday, saturday, today)).toBeNull()
  })

  it('is null within the tolerance beyond either bound', () => {
    expect(priceOutside(245.24 * 1.019, friday, saturday, today)).toBeNull()
    expect(priceOutside(234.55 * 0.981, friday, saturday, today)).toBeNull()
  })

  it('flags a price above the high, by how much', () => {
    const outside = priceOutside(515, friday, saturday, today)

    expect(outside?.deviation).toBeCloseTo(515 / 245.24 - 1)
    expect(outside?.session.high).toBe(245.24)
  })

  it('flags a price below the low, as a negative deviation', () => {
    expect(priceOutside(200, friday, saturday, today)?.deviation).toBeCloseTo(200 / 234.55 - 1)
  })

  it('can not tell without a session or its range', () => {
    expect(priceOutside(515, null, saturday, today)).toBeNull()
    expect(priceOutside(515, { ...friday, low: null }, saturday, today)).toBeNull()
  })

  it('can not tell for today, whose session has not finished', () => {
    expect(priceOutside(515, friday, saturday, saturday)).toBeNull()
  })

  it('can not tell without a positive price', () => {
    expect(priceOutside(0, friday, saturday, today)).toBeNull()
  })
})

describe('sessionIsEarlier', () => {
  it('tells a weekend from a trading day', () => {
    expect(sessionIsEarlier(friday, saturday)).toBe(true)
    expect(sessionIsEarlier(friday, day('2026-01-30'))).toBe(false)
  })
})

describe('unitsForAmount', () => {
  it('buys the whole units the amount covers', () => {
    expect(unitsForAmount(1000, 236.73, 0, 1)).toBe(4)
  })

  it('pays the fees out of the amount first', () => {
    // 4 units cost 400 plus 5 in fees: 405 is just enough.
    expect(unitsForAmount(405, 100, 5, 1)).toBe(4)
    expect(unitsForAmount(404.99, 100, 5, 1)).toBe(3)
  })

  it('converts at the FX rate into the Portfolio currency', () => {
    // 100 USD per unit at 0.9 EUR per USD is 90 EUR: 900 EUR buys 10.
    expect(unitsForAmount(900, 100, 0, 0.9)).toBe(10)
  })

  it('is null when not one unit fits or an input is missing', () => {
    expect(unitsForAmount(50, 100, 0, 1)).toBeNull()
    expect(unitsForAmount(1000, 0, 0, 1)).toBeNull()
    expect(unitsForAmount(1000, 100, 0, 0)).toBeNull()
  })
})
