import { describe, expect, it } from 'vitest'
import fixture from '../__fixtures__/cardParity.json'
import { radarCardExpected, type CardParityFixture } from '../testing/cardParity'

/**
 * The Radar still draws the cards the parity fixture records. The backend's
 * simulation engine checks its cards against the same file, so a change to a
 * card fails here until the fixture is regenerated (from `frontend/`, with a
 * Python that has the backend's dependencies:
 * `PYTHON=../.venv/bin/python npx vite-node scripts/generateVigorParity.ts`;
 * see the script for worktrees), then fails the backend's card parity test
 * until the engine follows.
 */
describe('Radar card parity fixture', () => {
  const { cards } = fixture as CardParityFixture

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
