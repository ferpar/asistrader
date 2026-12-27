import { describe, expect, it } from 'vitest'
import fixture from '../__fixtures__/presetParity.json'
import {
  applyGroupedView,
  CARD_SORT_KEYS,
  mergeWithDefault,
  SORT_KEY_DEFAULT_DIR,
  tickerSortKeyValue,
  type SortKey,
} from '../filterSort'
import {
  presetIndicators,
  presetRowsExpected,
  type PresetParityFixture,
} from '../testing/presetParity'

/**
 * The Radar still shows the rows the Preset parity fixture records. The
 * backend's simulation engine checks its Preset filters and sorts against the
 * same file, so a change to a filter or a sort fails here until the fixture is
 * regenerated (from `frontend/`, with a Python that has the backend's
 * dependencies:
 * `PYTHON=../.venv/bin/python npx vite-node scripts/generateVigorParity.ts`;
 * see the script for worktrees), then fails the backend's Preset parity test
 * until the engine follows.
 */
describe('Radar Preset parity fixture', () => {
  const { cards, presets } = fixture as PresetParityFixture
  const indicators = presetIndicators(cards)
  const symbols = indicators.map((i) => i.symbol)

  it.each(presets.map((p) => [p.name, p] as const))('%s matches the Radar', (_name, p) => {
    expect(presetRowsExpected(p.config, indicators)).toEqual(p.expected)
  })

  it('has every single filter pick some cards but not all', () => {
    const FILTERS = ['structure', 'trendSign', 'momentum', 'rsiZone', 'divergence']
    const single = presets.filter((p) => {
      const ticker = (p.config as { ticker?: object } | null)?.ticker
      const keys = Object.keys(p.config ?? {})
      return keys.length === 1 && !!ticker && Object.keys(ticker).every((k) => FILTERS.includes(k))
    })
    expect(single).toHaveLength(14)
    for (const p of single) {
      expect(p.expected.length, p.name).toBeGreaterThan(0)
      expect(p.expected.length, p.name).toBeLessThan(cards.length)
    }
  })

  it('has ties and empty values on every card sort key', () => {
    for (const key of CARD_SORT_KEYS.filter((k) => k !== 'symbol')) {
      const view = mergeWithDefault({ sort: { key } })
      const rows = applyGroupedView(indicators, {}, {}, view).indicators
      const values = rows.map((indicator) =>
        JSON.stringify(tickerSortKeyValue(key, { indicator, trades: [], liveMetrics: {}, now: new Date() })),
      )
      expect(values, key).toContain('null')
      expect(new Set(values).size, key).toBeLessThan(values.length - 1)
    }
  })

  it('falls back to the default sort for a trade sort key, as the Radar orders it without Trades', () => {
    const byDefault = presetRowsExpected({}, indicators)
    const tradeKeys = (Object.keys(SORT_KEY_DEFAULT_DIR) as SortKey[]).filter((k) => !CARD_SORT_KEYS.includes(k))
    expect(tradeKeys).toHaveLength(10)
    for (const key of tradeKeys) {
      for (const dir of ['asc', 'desc'] as const) {
        const radar = applyGroupedView(indicators, {}, {}, mergeWithDefault({ sort: { key, dir } }))
        expect(radar.indicators.map((i) => i.symbol), `${key} ${dir}`).toEqual(byDefault)
        expect(presetRowsExpected({ sort: { key, dir } }, indicators), `${key} ${dir}`).toEqual(byDefault)
      }
    }
    expect(byDefault).toHaveLength(symbols.length)
  })
})

