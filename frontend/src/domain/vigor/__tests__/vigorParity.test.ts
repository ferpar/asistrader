import { describe, expect, it } from 'vitest'
import fixture from '../__fixtures__/vigorParity.json'
import { DEFAULT_WEIGHTS } from '../../screening/screeningScore'
import { parityExpected, type ParityFixture } from '../testing/parity'

/**
 * The radar still computes what the Vigor parity fixture records. The backend
 * checks its port against the same file, so a change to an indicator Vigor
 * uses fails here until the fixture is regenerated (from `frontend/`, with a
 * Python that has the backend's dependencies:
 * `PYTHON=../.venv/bin/python npx vite-node scripts/generateVigorParity.ts`;
 * see the script for worktrees), then fails the backend's parity test until
 * the port follows.
 *
 * Each case's final Vigor comes from the backend (the frontend has no Vigor
 * formula), so here it is held to what the frontend knows of it. Its raw
 * metrics must be **bit-identical** to the radar's: the backend port's
 * technical metrics must reproduce the TypeScript's exactly on these cases,
 * not just within the backend's 1e-9, so a regenerated fixture whose port
 * hasn't followed an indicator change fails here. Its weights must be
 * Screening's technical weights (which the backend's mirror), and its
 * normalised scores, contributions and score must follow from the bounds the
 * fixture records.
 */

/** Each Vigor metric as Screening's technical metric it scores. */
const SCREENING_METRIC = {
  trend_rate: 'avgAnnualizedTir',
  bullish: 'bullishScore',
  divergence: 'divergence',
  rsi_band: 'rsiBand',
  change: 'momentum',
} as const

/** Within rounding: the backend sums with Python's sum(), which is compensated. */
function expectCloseTo(actual: number | null, expected: number | null) {
  expect(actual === null).toBe(expected === null)
  if (actual === null || expected === null) return
  expect(Math.abs(actual - expected)).toBeLessThanOrEqual(1e-12 * Math.max(1, Math.abs(expected)))
}

describe('Vigor parity fixture', () => {
  const { cases, vigor_definition: definition } = fixture as ParityFixture

  it('covers every divergence strength, both ways', () => {
    const seen = new Set(
      cases.flatMap(({ expected: { divergence } }) => [
        divergence.bearish && `bearish:${divergence.bearish}`,
        divergence.bullish && `bullish:${divergence.bullish}`,
      ]),
    )
    for (const side of ['bearish', 'bullish']) {
      for (const strength of ['weak', 'moderate', 'strong']) {
        expect(seen).toContain(`${side}:${strength}`)
      }
    }
  })

  it('pins every bound: two distinct values of each metric strictly inside its bounds', () => {
    for (const key of definition.metrics) {
      const inside = new Set(
        cases
          .map((c) => c.vigor.metrics.find((m) => m.key === key)?.normalized)
          .filter((n): n is number => n != null && n > 0 && n < 1),
      )
      expect(inside.size, key).toBeGreaterThanOrEqual(2)
    }
  })

  it.each(cases.map((c) => [c.name, c] as const))('%s matches the radar indicators', (_name, c) => {
    // JSON round-trips doubles exactly, so the match is exact.
    expect(parityExpected(c.closes)).toEqual(c.expected)
  })

  it("defines Vigor over Screening's technical metrics and weights, every case under its bounds version", () => {
    expect(definition.metrics).toEqual(Object.keys(SCREENING_METRIC))
    for (const key of definition.metrics) {
      expect(definition.weights[key], key).toBe(DEFAULT_WEIGHTS.technical[SCREENING_METRIC[key]])
    }
    expect(definition.bounds_version).toMatch(/^[0-9a-f]{16}$/)
    expect(new Set(cases.map((c) => c.vigor.bounds_version))).toEqual(new Set([definition.bounds_version]))
  })

  it.each(cases.map((c) => [c.name, c] as const))('%s records a Vigor scored from the radar metrics', (_name, c) => {
    const { technical } = parityExpected(c.closes)
    // Vigor drops divergence without an RSI, where Screening's 0 can't tell.
    const divergence = technical.rsiLatest === null ? null : technical.divergence
    expect(c.vigor.metrics.map((m) => [m.key, m.value])).toEqual([
      ['trend_rate', technical.avgAnnualizedTir],
      ['bullish', technical.bullishScore],
      ['divergence', divergence],
      ['rsi_band', technical.rsiBand],
      ['change', technical.momentum],
    ])
  })

  it.each(cases.map((c) => [c.name, c] as const))('%s adds up under the weights and bounds', (_name, c) => {
    const { metrics, score } = c.vigor
    const present = metrics.filter((m) => m.value !== null).reduce((sum, m) => sum + m.weight, 0)
    for (const m of metrics) {
      expect(m.weight, m.key).toBe(DEFAULT_WEIGHTS.technical[SCREENING_METRIC[m.key]])
      if (m.value === null) {
        expect([m.key, m.normalized, m.contribution]).toEqual([m.key, null, null])
        continue
      }
      const { low, high } = definition.bounds[m.key]
      // The same operations as the backend's, so the same double.
      expect(m.normalized, m.key).toBe(Math.min(1, Math.max(0, (m.value - low) / (high - low))))
      expectCloseTo(m.contribution, (100 * m.weight * (m.normalized as number)) / present)
    }
    const contributions = metrics.filter((m) => m.contribution !== null).map((m) => m.contribution as number)
    expectCloseTo(score, contributions.length ? contributions.reduce((a, b) => a + b, 0) : null)
  })
})
