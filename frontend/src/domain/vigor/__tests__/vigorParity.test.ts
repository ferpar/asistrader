import { describe, expect, it } from 'vitest'
import fixture from '../__fixtures__/vigorParity.json'
import { parityExpected, type ParityFixture } from '../testing/parity'

/**
 * The radar still computes what the Vigor parity fixture records. The backend
 * checks its port against the same file, so a change to an indicator Vigor
 * uses fails here until the fixture is regenerated
 * (`npx vite-node scripts/generateVigorParity.ts`), then fails the backend's
 * parity test until the port follows.
 */
describe('Vigor parity fixture', () => {
  const { cases } = fixture as ParityFixture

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

  it.each(cases.map((c) => [c.name, c] as const))('%s matches the radar indicators', (_name, c) => {
    // JSON round-trips doubles exactly, so the match is exact.
    expect(parityExpected(c.closes)).toEqual(c.expected)
  })
})
