import { describe, expect, it } from 'vitest'
import { Decimal } from '../../shared/Decimal'
import type { Lot } from '../../portfolio/types'
import type { DatedClose } from '../../radar/types'
import { parseDateOnly } from '../../../utils/dateOnly'
import {
  addYears,
  computeTargetPace,
  dayIso,
  formatTargetPace,
  isoDay,
  targetPaceSortValue,
  type TargetPace,
  type TargetYear,
} from '../targetPace'
import { holdingBaseline, holdingTargetYear } from '../holdingYear'

/**
 * Closes one calendar day apart (a market open every day, so sessions and
 * days coincide), ending on `end`: the last 50 sessions move by `step50`
 * each, the 150 before them by `stepOlder`, so the 50-session speed is
 * `step50` and the 200-session speed their weighted mean.
 */
function series(end: string, last: number, step50: number, stepOlder: number, count = 201): DatedClose[] {
  const closes: number[] = [last]
  for (let i = 1; i < count; i++) {
    closes.unshift(closes[0] - (i <= 50 ? step50 : stepOlder))
  }
  const endDay = isoDay(end)
  return closes.map((close, i) => ({ date: dayIso(endDay - (count - 1 - i)), close }))
}

const YEAR: TargetYear = { start: '2026-01-01', startPrice: 100, basis: 'average cost', deadline: '2027-01-01' }
const AS_OF = '2026-09-03' // 120 days left to the deadline

describe('computeTargetPace', () => {
  it('is ahead when both speeds reach the target before the deadline', () => {
    // 20 to go: 20 days at +1/day, 40 days at the 200-session speed (+0.5).
    const closes = series(AS_OF, 110, 1, 1 / 3)
    const pace = computeTargetPace(closes, YEAR, 0.3, AS_OF)!

    expect(pace.targetPrice).toBeCloseTo(130)
    expect(pace.daysLeft).toBe(120)
    expect(pace.eta50).toBeCloseTo(20)
    expect(pace.eta200).toBeCloseTo(40)
    expect(pace.state).toBe('ahead')
    expect([pace.lo, pace.hi]).toEqual([80, 100])
    expect(formatTargetPace(pace)).toBe('ahead 80–100d')
  })

  it('is behind when both speeds reach the target after the deadline', () => {
    // 20 to go at +0.1/day = 200 days, at +0.05/day = 400 days.
    const closes = series(AS_OF, 110, 0.1, 1 / 30)
    const pace = computeTargetPace(closes, YEAR, 0.3, AS_OF)!

    expect(pace.state).toBe('behind')
    expect([pace.lo, pace.hi]).toEqual([-280, -80])
    expect(formatTargetPace(pace)).toBe('behind 80–280d')
  })

  it('is on pace when the range straddles the deadline', () => {
    // 20 to go at +0.25/day = 80 days, at +0.125/day = 160 days.
    const closes = series(AS_OF, 110, 0.25, 0.25 / 3)
    const pace = computeTargetPace(closes, YEAR, 0.3, AS_OF)!

    expect(pace.state).toBe('on-pace')
    expect([pace.lo, pace.hi]).toEqual([-40, 40])
    expect(formatTargetPace(pace)).toBe('on pace')
  })

  it('is receding when neither speed approaches the target', () => {
    const closes = series(AS_OF, 110, -0.5, -0.1)
    const pace = computeTargetPace(closes, YEAR, 0.3, AS_OF)!

    expect(pace.state).toBe('receding')
    expect([pace.eta50, pace.eta200]).toEqual(['receding', 'receding'])
    expect(pace.lo).toBeNull()
    expect(formatTargetPace(pace)).toBe('receding')
  })

  it('ranges over the speed that approaches when the other recedes, and flags it', () => {
    // Recent 50 sessions fall; the 200-session speed still climbs (+0.25).
    const closes = series(AS_OF, 110, -0.5, 0.5)
    const pace = computeTargetPace(closes, YEAR, 0.3, AS_OF)!

    expect(pace.eta50).toBe('receding')
    expect(pace.eta200).toBeCloseTo(80)
    expect(pace.state).toBe('ahead')
    expect([pace.lo, pace.hi]).toEqual([40, 40])
    expect(formatTargetPace(pace)).toBe('ahead 40d ↘')
  })

  it('is reached when the price is at or beyond the target, whatever the speeds', () => {
    const at = computeTargetPace(series(AS_OF, 130, -1, -1), YEAR, 0.3, AS_OF)!
    expect(at.state).toBe('reached')
    expect(formatTargetPace(at)).toBe('reached')

    // Reached needs no speed: two closes are enough.
    const short = computeTargetPace(series(AS_OF, 140, 1, 1, 2), YEAR, 0.3, AS_OF)!
    expect(short.state).toBe('reached')
  })

  it('follows the Yearly Target', () => {
    const closes = series(AS_OF, 110, 1, 1 / 3)
    expect(computeTargetPace(closes, YEAR, 0.05, AS_OF)!.state).toBe('reached')
    expect(computeTargetPace(closes, YEAR, 0.5, AS_OF)!.targetPrice).toBeCloseTo(150)
  })

  it('counts sessions as calendar days at the market’s own rhythm', () => {
    // Same closes two calendar days apart: every session takes 2 days.
    const daily = series(AS_OF, 110, 1, 1 / 3)
    const endDay = isoDay(AS_OF)
    const spaced = daily.map((c, i) => ({ ...c, date: dayIso(endDay - 2 * (daily.length - 1 - i)) }))
    const pace = computeTargetPace(spaced, YEAR, 0.3, AS_OF)!

    expect(pace.eta50).toBeCloseTo(40)
    expect(pace.eta200).toBeCloseTo(80)
  })

  describe('with missing data', () => {
    it('uses the 50-session speed alone under 200 sessions of history', () => {
      const closes = series(AS_OF, 110, 1, 1, 120)
      const pace = computeTargetPace(closes, YEAR, 0.3, AS_OF)!

      expect(pace.eta200).toBeNull()
      expect(pace.eta50).toBeCloseTo(20)
      expect([pace.lo, pace.hi]).toEqual([100, 100])
      expect(formatTargetPace(pace)).toBe('ahead 100d')
    })

    it('has no Target Pace under 50 sessions of history (unless reached)', () => {
      expect(computeTargetPace(series(AS_OF, 110, 1, 1, 30), YEAR, 0.3, AS_OF)).toBeNull()
    })

    it('has no Target Pace without closes, start price or target', () => {
      const closes = series(AS_OF, 110, 1, 1)
      expect(computeTargetPace([], YEAR, 0.3, AS_OF)).toBeNull()
      expect(computeTargetPace(closes, { ...YEAR, startPrice: 0 }, 0.3, AS_OF)).toBeNull()
      expect(computeTargetPace(closes, YEAR, 0, AS_OF)).toBeNull()
    })
  })
})

describe('targetPaceSortValue', () => {
  const pace = (over: Partial<TargetPace>): TargetPace => ({
    state: 'ahead',
    year: YEAR,
    yearlyTarget: 0.3,
    targetPrice: 130,
    price: 110,
    priceDate: AS_OF,
    daysLeft: 120,
    eta50: null,
    eta200: null,
    lo: null,
    hi: null,
    ...over,
  })

  it('sorts by the middle of the days-ahead range, reached on top and receding at the bottom', () => {
    const values = [
      targetPaceSortValue(pace({ state: 'behind', lo: -40, hi: -10 })),
      targetPaceSortValue(pace({ state: 'reached' })),
      targetPaceSortValue(pace({ state: 'ahead', lo: 20, hi: 60 })),
      targetPaceSortValue(pace({ state: 'receding' })),
      targetPaceSortValue(pace({ state: 'on-pace', lo: -5, hi: 15 })),
    ]
    expect(values).toEqual([-25, Infinity, 40, -Infinity, 5])
    expect(targetPaceSortValue(null)).toBeNull()
  })
})

describe('addYears', () => {
  it('adds calendar years, a 29 February landing on 28 February', () => {
    expect(addYears('2025-03-04', 1)).toBe('2026-03-04')
    expect(addYears('2024-02-29', 1)).toBe('2025-02-28')
    expect(addYears('2024-02-29', 4)).toBe('2028-02-29')
  })
})

function lot(date: string, units: number, buyPrice: number, cost: number): Lot {
  return {
    date: parseDateOnly(date),
    units: Decimal.from(units),
    buyPrice: Decimal.from(buyPrice),
    cost: Decimal.from(cost),
    value: Decimal.from(cost),
    unrealizedGain: Decimal.from(0),
    unrealizedGainPct: 0,
    daysOpen: 0,
    xirr: null,
  }
}

describe('holdingBaseline', () => {
  it('averages the Lots’ dates by cost and their buy prices by units', () => {
    // 1000 on Jan 1 and 3000 on Jan 11: the cost-weighted date is Jan 8.5 → Jan 9 (rounded).
    const baseline = holdingBaseline([lot('2026-01-01', 10, 100, 1000), lot('2026-01-11', 20, 150, 3000)])!

    expect(baseline.openDate).toBe('2026-01-09')
    expect(baseline.costPrice).toBeCloseTo((10 * 100 + 20 * 150) / 30)
  })

  it('is null without Lots', () => {
    expect(holdingBaseline([])).toBeNull()
  })
})

describe('holdingTargetYear', () => {
  const baseline = { openDate: '2025-03-04', costPrice: 80 }
  // Daily closes from 2025-03-01 to 2026-12-19, rising by 0.1 a day.
  const closes: DatedClose[] = Array.from({ length: isoDay('2026-12-19') - isoDay('2025-03-01') + 1 }, (_, i) => ({
    date: dayIso(isoDay('2025-03-01') + i),
    close: 70 + 0.1 * i,
  }))

  it('runs from the open date at the cost price in the first year', () => {
    expect(holdingTargetYear(baseline, closes, '2026-03-03')).toEqual({
      start: '2025-03-04',
      startPrice: 80,
      basis: 'average cost',
      deadline: '2026-03-04',
    })
  })

  it('re-anchors on the anniversary at that day’s close, due on the next one', () => {
    const year = holdingTargetYear(baseline, closes, '2026-12-19')!
    const anniversaryClose = closes.find((c) => c.date === '2026-03-04')!.close

    expect(year).toEqual({
      start: '2026-03-04',
      startPrice: anniversaryClose,
      basis: 'anniversary close',
      deadline: '2027-03-04',
    })
  })

  it('anchors on the last close before an anniversary that fell on a closed day', () => {
    const gappy = closes.filter((c) => c.date !== '2026-03-04' && c.date !== '2026-03-03')
    const year = holdingTargetYear(baseline, gappy, '2026-12-19')!

    expect(year.startPrice).toBe(closes.find((c) => c.date === '2026-03-02')!.close)
  })

  it('is due on the next anniversary, so it is never overdue', () => {
    const year = holdingTargetYear(baseline, closes, '2026-03-04')!
    expect(year.start).toBe('2026-03-04')
    expect(year.deadline).toBe('2027-03-04')
  })

  it('is null when the closes don’t reach back to the anniversary', () => {
    const recent = closes.filter((c) => c.date >= '2026-06-01')
    expect(holdingTargetYear(baseline, recent, '2026-12-19')).toBeNull()
  })

  it('feeds Target Pace against the re-anchored target', () => {
    const asOf = '2026-12-19'
    const year = holdingTargetYear(baseline, closes, asOf)!
    const pace = computeTargetPace(closes, year, 0.3, asOf)!

    expect(pace.targetPrice).toBeCloseTo(year.startPrice * 1.3)
    expect(pace.daysLeft).toBe(isoDay('2027-03-04') - isoDay(asOf))
  })
})
