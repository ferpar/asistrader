import { describe, expect, it } from 'vitest'
import fixture from '../../vigor/__fixtures__/vigorParity.json'
import type { ParityFixture } from '../../vigor/testing/parity'
import { radarCardExpected } from '../testing/cardParity'

/**
 * The Radar still draws the cards the parity fixture records. The backend's
 * simulation engine checks its cards against the same file, so a change to a
 * card fails here until the fixture is regenerated
 * (`npx vite-node scripts/generateVigorParity.ts`), then fails the backend's
 * card parity test until the engine follows.
 */
describe('Radar card parity fixture', () => {
  const { cards } = fixture as ParityFixture

  it('covers instrument and Benchmark cards, divergence lines and Momentum Scores', () => {
    const kinds = new Set(cards.map((c) => c.input.kind))
    expect(kinds).toEqual(new Set(['instrument', 'benchmark']))
    expect(cards.some((c) => c.expected.rsi.divergence.bearish && c.expected.rsi.divergence.bullish)).toBe(true)
    expect(cards.some((c) => c.expected.momentum?.score != null)).toBe(true)
    expect(cards.some((c) => c.input.dates.some((d) => d > c.input.asOf))).toBe(true)
  })

  it.each(cards.map((c) => [c.name, c] as const))('%s matches the Radar card', (_name, c) => {
    // JSON round-trips doubles exactly, so the match is exact.
    expect(radarCardExpected(c.input)).toEqual(c.expected)
  })
})
