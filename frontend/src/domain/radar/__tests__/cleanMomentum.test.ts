import { describe, expect, it } from 'vitest'
import { computeCleanMomentum, computeMomentum, computeSmaStructure } from '../indicators'

const steady = (drift: number, n = 253) => Array.from({ length: n }, (_, i) => 100 * Math.exp(drift * i))
const FLAT = Array.from({ length: 253 }, () => 100)
const JUMP = [...FLAT.slice(15), ...Array.from({ length: 15 }, () => 122)]

describe('computeCleanMomentum', () => {
  // The worked examples of #175 (the backend's test_clean_momentum.py has them too).
  it.each([
    ['a steady climb', steady(0.001), 0.0967816, 0.0967816, 10],
    ['a steady decline', steady(-0.001), -0.0826806, -0.0826806, 0],
    ['flat, then a one-day jump', JUMP, 0.22, 0.1089651, 9],
    ['a flat series', FLAT, 0, 0, 0],
  ])('scores %s', (_name, closes, momentum, clean, bullish) => {
    expect(closes).toHaveLength(253)
    expect(Math.abs(computeMomentum(closes).score! - momentum)).toBeLessThan(1e-6)
    expect(Math.abs(computeCleanMomentum(closes).score! - clean)).toBeLessThan(1e-6)
    expect(computeSmaStructure(closes, closes[closes.length - 1]).bullishScore).toBe(bullish)
  })

  it("gives each window's trend and fit", () => {
    const { fit1m, fit1y } = computeCleanMomentum(steady(0.001))
    expect(fit1m.trend).toBeCloseTo(Math.exp(0.021) - 1, 10)
    expect(fit1m.r2).toBeCloseTo(1, 10)
    expect(fit1y.trend).toBeCloseTo(Math.exp(0.252) - 1, 10)
    expect(computeCleanMomentum(JUMP).fit1y.r2).toBeCloseTo(0.16794, 4)
  })

  it('ranks a steady climb above a jump of the same Momentum Score', () => {
    // The drift whose Momentum Score is the jump's 22%.
    let [lo, hi] = [0, 0.01]
    for (let i = 0; i < 60; i++) {
      const mid = (lo + hi) / 2
      if (computeMomentum(steady(mid)).score! < 0.22) lo = mid
      else hi = mid
    }
    expect(computeMomentum(steady(lo)).score).toBeCloseTo(computeMomentum(JUMP).score!, 10)
    expect(computeCleanMomentum(steady(lo)).score!).toBeGreaterThan(1.9 * computeCleanMomentum(JUMP).score!)
  })

  it('has no trend and no R² on a flat window, or one too flat to tell apart', () => {
    expect(computeCleanMomentum(FLAT).fit1m).toEqual({ trend: 0, r2: null })
    const nearly = FLAT.map((c, i) => (i % 2 ? c : c + 1.5e-14))
    expect(new Set(nearly).size).toBe(2)
    const { fit1m, score } = computeCleanMomentum(nearly)
    expect(fit1m.trend).toBeCloseTo(0, 10)
    expect(score).toBeCloseTo(0, 10)
  })

  it('needs all four windows for a score', () => {
    const short = computeCleanMomentum(steady(0.001, 251))
    expect(short.fit6m.trend).not.toBeNull()
    expect(short.fit1y).toEqual({ trend: null, r2: null })
    expect(short.score).toBeNull()
    expect(computeCleanMomentum([])).toEqual(computeCleanMomentum([null]))
  })

  it.each([
    ['missing', null],
    ['zero', 0],
    ['negative', -5],
  ])('has no score with an adjusted close %s inside a window', (_name, bad) => {
    const closes: (number | null)[] = steady(0.001)
    closes[120] = bad // Inside the year only.
    const clean = computeCleanMomentum(closes)
    expect(clean.fit6m.trend).not.toBeNull()
    expect(clean.fit1y).toEqual({ trend: null, r2: null })
    expect(clean.score).toBeNull()
  })
})
