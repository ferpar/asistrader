import { describe, expect, it } from 'vitest'
import fixture from '../__fixtures__/vigorParity.json'
import { parityExpected, type ParityFixture } from '../testing/parity'

/**
 * The radar still computes what the Vigor parity fixture records. The backend
 * checks its port against the same file, so a change to an indicator Vigor
 * uses fails here until the fixture is regenerated
 * (`npx vite-node scripts/generateVigorParity.ts`), then fails the backend's
 * parity test until the port follows.
 *
 * Each case's final Vigor comes from the backend (the frontend has no Vigor
 * formula), so here it is held to the radar's side of it: it was scored from
 * exactly the metrics the radar computes. Until the port follows an indicator
 * change and the fixture is regenerated again, that fails too.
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

  it('scores every case under one bounds version', () => {
    const versions = new Set(cases.map((c) => c.vigor.bounds_version))
    expect(versions.size).toBe(1)
    expect([...versions][0]).toMatch(/^[0-9a-f]{16}$/)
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
    const scored = c.vigor.metrics.filter((m) => m.value !== null)
    expect(c.vigor.score === null).toBe(scored.length === 0)
    for (const m of c.vigor.metrics) expect(m.contribution === null).toBe(m.value === null)
  })
})
