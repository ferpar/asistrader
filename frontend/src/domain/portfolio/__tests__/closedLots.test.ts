import { describe, expect, it } from 'vitest'
import { closedLotsBySell, closedLotTotals, groupClosedLotsByTicker } from '../closedLots'
import { closedLot } from '../testing/fixtures'

// Sell 7 consumed two SPY Lots, Sell 9 a QQQ Lot and Sell 11 the rest of the second SPY Lot.
const A = closedLot(7, 'SPY', '2024-01-02', '2024-01-04', 10, 1010, 1395.33)
const B = closedLot(7, 'SPY', '2024-01-03', '2024-01-04', 5, 600, 697.67)
const C = closedLot(9, 'QQQ', '2024-01-02', '2024-01-05', 1, 400, 390)
const D = closedLot(11, 'SPY', '2024-01-03', '2024-01-08', 5, 600, 650)

describe('closedLotTotals', () => {
  it('adds up units, cost, proceeds and Realized Gain, relative to cost', () => {
    const totals = closedLotTotals([A, B])

    expect(totals.count).toBe(2)
    expect(totals.units.toNumber()).toBe(15)
    expect(totals.cost.toNumber()).toBe(1610)
    expect(totals.proceeds.toNumber()).toBe(2093)
    expect(totals.realizedGain.toNumber()).toBe(483)
    expect(totals.realizedGainPct).toBeCloseTo(483 / 1610)
  })

  it('is zero, with no relative gain, for no Closed Lots', () => {
    const totals = closedLotTotals([])

    expect(totals.count).toBe(0)
    expect(totals.realizedGain.toNumber()).toBe(0)
    expect(totals.realizedGainPct).toBeNull()
  })

  it('sums in Decimal, without float drift', () => {
    // As floats, 0.1 + 0.2 is 0.30000000000000004.
    const totals = closedLotTotals([
      closedLot(1, 'SPY', '2024-01-02', '2024-01-04', 1, 1, 1.1),
      closedLot(1, 'SPY', '2024-01-03', '2024-01-04', 1, 1, 1.2),
    ])

    expect(totals.realizedGain.toString()).toBe('0.3')
    expect(totals.proceeds.toString()).toBe('2.3')
  })
})

describe('closedLotsBySell', () => {
  it('keys each Sell to its Closed Lots, in their order', () => {
    const bySell = closedLotsBySell([A, B, C, D])

    expect(bySell.get(7)).toEqual([A, B])
    expect(bySell.get(9)).toEqual([C])
    expect(bySell.get(11)).toEqual([D])
    expect(bySell.get(1)).toBeUndefined()
  })
})

describe('groupClosedLotsByTicker', () => {
  it('groups by ticker, alphabetically, with per-ticker totals', () => {
    const groups = groupClosedLotsByTicker([A, B, C, D])

    expect(groups.map((g) => g.ticker)).toEqual(['QQQ', 'SPY'])
    expect(groups[1].lots).toEqual([A, B, D])
    expect(groups[1].totals.count).toBe(3)
    expect(groups[1].totals.realizedGain.toNumber()).toBe(533)
    expect(groups[0].totals.realizedGain.toNumber()).toBe(-10)
  })
})
