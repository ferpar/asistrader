import { describe, expect, it } from 'vitest'
import { buildTickerIndicators } from '../../../domain/radar/indicatorBuild'
import type { TickerIndicators } from '../../../domain/radar/types'
import { MEASURE_COLUMNS } from '../measureColumns'
import {
  choiceOptions,
  describeChoice,
  describeThreshold,
  filterRows,
  fromInputValue,
  hasActiveFilters,
  matchesChoice,
  matchesThreshold,
  measureFields,
  parseRowFilters,
  toInputValue,
  type ChoiceField,
  type FilterField,
  type RowFilters,
} from '../rowFilters'

interface Row {
  symbol: string
  name: string | null
  indicators: TickerIndicators | undefined
}

function measured(score: number | null, rsi: number | null): TickerIndicators {
  const base = buildTickerIndicators('X', [], null)
  return { ...base, momentum: { ...base.momentum, score }, rsi: { ...base.rsi, latest: rsi } }
}

const row = (symbol: string, name: string | null, indicators?: TickerIndicators): Row => ({
  symbol,
  name,
  indicators,
})

const FIELDS = measureFields((r: Row) => r.indicators)
const text = (r: Row) => [r.symbol, r.name]
const symbols = (rows: Row[]) => rows.map((r) => r.symbol)

const ROWS = [
  row('AAA', 'Alpha Corp', measured(0.1, 60)),
  row('BBB', 'Beta Inc', measured(0.2, 80)),
  row('CCC', null, measured(-0.1, 40)),
  row('DDD', 'Delta', measured(null, 50)), // too little history for a Momentum Score
  row('EEE', 'Echo', undefined), // not measured at all
]

const filters = (partial: Partial<RowFilters>): RowFilters => ({ thresholds: [], choices: [], search: '', ...partial })

describe('filterRows', () => {
  it('keeps every row, in order, when nothing filters', () => {
    expect(symbols(filterRows(ROWS, filters({}), FIELDS, text))).toEqual(['AAA', 'BBB', 'CCC', 'DDD', 'EEE'])
    expect(hasActiveFilters(filters({ search: '  ' }))).toBe(false)
  })

  it('combines thresholds with AND', () => {
    const momentumUp = filters({ thresholds: [{ field: 'momentum', op: '>', value: 0 }] })
    expect(symbols(filterRows(ROWS, momentumUp, FIELDS, text))).toEqual(['AAA', 'BBB'])

    const both = filters({
      thresholds: [
        { field: 'momentum', op: '>', value: 0 },
        { field: 'rsi', op: '<', value: 70 },
      ],
    })
    expect(symbols(filterRows(ROWS, both, FIELDS, text))).toEqual(['AAA'])
  })

  it('never matches a row with no value for a filtered measure, either way', () => {
    const above = filters({ thresholds: [{ field: 'momentum', op: '>', value: -100 }] })
    const below = filters({ thresholds: [{ field: 'momentum', op: '<', value: 100 }] })
    expect(symbols(filterRows(ROWS, above, FIELDS, text))).toEqual(['AAA', 'BBB', 'CCC'])
    expect(symbols(filterRows(ROWS, below, FIELDS, text))).toEqual(['AAA', 'BBB', 'CCC'])
    expect(matchesThreshold(null, { field: 'rsi', op: '<', value: 1 })).toBe(false)
    expect(matchesThreshold(NaN, { field: 'rsi', op: '<', value: 1 })).toBe(false)
  })

  it('compares strictly', () => {
    expect(matchesThreshold(70, { field: 'rsi', op: '<', value: 70 })).toBe(false)
    expect(matchesThreshold(70, { field: 'rsi', op: '>', value: 70 })).toBe(false)
  })

  it('searches ticker or name, case-insensitively, alongside the thresholds', () => {
    expect(symbols(filterRows(ROWS, filters({ search: 'bb' }), FIELDS, text))).toEqual(['BBB'])
    expect(symbols(filterRows(ROWS, filters({ search: ' corp ' }), FIELDS, text))).toEqual(['AAA'])
    expect(symbols(filterRows(ROWS, filters({ search: 'zzz' }), FIELDS, text))).toEqual([])

    const searchAndThreshold = filters({
      search: 'e', // Beta, Delta, Echo, and EEE
      thresholds: [{ field: 'rsi', op: '>', value: 45 }],
    })
    expect(symbols(filterRows(ROWS, searchAndThreshold, FIELDS, text))).toEqual(['BBB', 'DDD'])
  })

  it('ignores a threshold on a field the table does not offer', () => {
    const unknown = filters({ thresholds: [{ field: 'nope', op: '>', value: 0 }] })
    expect(filterRows(ROWS, unknown, FIELDS, text)).toHaveLength(ROWS.length)
  })
})

describe('measureFields', () => {
  it('offers every shared measure column, by its header label', () => {
    expect(FIELDS.map((f) => f.key)).toEqual(MEASURE_COLUMNS.map((c) => c.key))
    expect(FIELDS.map((f) => f.label)).toEqual(MEASURE_COLUMNS.map((c) => c.label))
  })
})

describe('threshold values', () => {
  const momentum = FIELDS.find((f) => f.key === 'momentum')!
  const rsi = FIELDS.find((f) => f.key === 'rsi')!

  it('are typed in percent for percentage measures and as shown otherwise', () => {
    expect(fromInputValue('5', momentum)).toBe(0.05)
    expect(fromInputValue('70', rsi)).toBe(70)
    expect(toInputValue(0.07, momentum)).toBe('7')
    expect(toInputValue(70, rsi)).toBe('70')
    expect(fromInputValue('', rsi)).toBeNull()
    expect(fromInputValue('abc', rsi)).toBeNull()
  })

  it('read on the chip as the column shows them', () => {
    expect(describeThreshold({ field: 'momentum', op: '>', value: 0.05 }, momentum)).toBe('Momentum > 5.00%')
    expect(describeThreshold({ field: 'rsi', op: '<', value: 70 }, rsi)).toBe('RSI < 70')
  })
})

describe('parseRowFilters', () => {
  const keys = new Set(FIELDS.map((f: FilterField<Row>) => f.key))

  it('keeps valid filters', () => {
    const saved = { thresholds: [{ field: 'rsi', op: '<', value: 70 }], choices: [], search: 'abc' }
    expect(parseRowFilters(saved, keys)).toEqual(saved)
  })

  it('reads filters saved before "is one of" existed', () => {
    const saved = { thresholds: [{ field: 'rsi', op: '<', value: 70 }], search: 'abc' }
    expect(parseRowFilters(saved, keys)).toEqual({ ...saved, choices: [] })
  })

  it('keeps valid "is one of" filters and drops unknown fields, empty selections and non-strings', () => {
    const saved = {
      thresholds: [],
      choices: [
        { field: 'market', values: ['ES', 'US'] },
        { field: 'gone', values: ['X'] },
        { field: 'market', values: [] },
        { field: 'kind', values: ['curated', 3, null] },
        { field: 'kind', values: 'curated' },
        null,
      ],
      search: '',
    }
    expect(parseRowFilters(saved, keys, new Set(['market', 'kind']))).toEqual({
      thresholds: [],
      choices: [
        { field: 'market', values: ['ES', 'US'] },
        { field: 'kind', values: ['curated'] },
      ],
      search: '',
    })
  })

  it('drops unknown fields and malformed thresholds, keeping the rest', () => {
    const saved = {
      thresholds: [
        { field: 'rsi', op: '<', value: 70 },
        { field: 'gone', op: '<', value: 1 },
        { field: 'momentum', op: '>=', value: 0 },
        { field: 'momentum', op: '>', value: '0' },
        { field: 'momentum', op: '>', value: null },
        null,
        'rsi<70',
        { field: 'momentum', op: '>', value: 0 },
      ],
      search: 42,
    }
    expect(parseRowFilters(saved, keys)).toEqual({
      thresholds: [
        { field: 'rsi', op: '<', value: 70 },
        { field: 'momentum', op: '>', value: 0 },
      ],
      choices: [],
      search: '',
    })
  })

  it('starts unfiltered from anything that is not a filter object', () => {
    for (const raw of [null, 'x', 3, [], { thresholds: 'rsi' }]) {
      expect(parseRowFilters(raw, keys)).toEqual({ thresholds: [], choices: [], search: '' })
    }
  })
})

describe('"is one of" filters', () => {
  interface Listed {
    name: string
    markets: string[]
  }
  const MARKET: ChoiceField<Listed> = {
    key: 'market',
    label: 'Market',
    values: (row) => row.markets,
    labelOf: (code) => ({ ES: 'Spain', US: 'United States', JP: 'Japan' })[code] ?? code,
  }
  const spain = { name: 'Spain', markets: ['ES'] }
  const power = { name: 'Power', markets: ['US', 'ES', 'JP'] }
  const usJp = { name: 'US-JP', markets: ['US', 'JP'] }
  const unknown = { name: 'Unknown', markets: [] }
  const rows = [spain, power, usJp, unknown]
  const only = (...values: string[]) => ({ field: 'market', values })
  const names = (filter: { field: string; values: string[] }) =>
    filterRows(rows, { thresholds: [], choices: [filter], search: '' }, [], () => [], [MARKET]).map((r) => r.name)

  it('keeps a single-Market row when its Market is selected', () => {
    expect(matchesChoice(['ES'], only('ES'))).toBe(true)
    expect(matchesChoice(['ES'], only('US'))).toBe(false)
  })

  it('keeps a mixed row only when every one of its Markets is selected', () => {
    expect(names(only('ES'))).toEqual(['Spain'])
    expect(names(only('US', 'JP'))).toEqual(['US-JP'])
    expect(names(only('ES', 'US', 'JP'))).toEqual(['Spain', 'Power', 'US-JP'])
  })

  it('never keeps a row with no known value', () => {
    expect(matchesChoice([], only('ES', 'US'))).toBe(false)
  })

  it('combines with thresholds and search (AND), and counts as active', () => {
    const filters: RowFilters = { thresholds: [], choices: [only('ES', 'US', 'JP')], search: 'pow' }
    expect(hasActiveFilters({ thresholds: [], choices: [only('ES')], search: '' })).toBe(true)
    expect(filterRows(rows, filters, [], (r) => [r.name], [MARKET]).map((r) => r.name)).toEqual(['Power'])
  })

  it('ignores a filter on a field the table does not offer', () => {
    const filters: RowFilters = { thresholds: [], choices: [{ field: 'gone', values: ['x'] }], search: '' }
    expect(filterRows(rows, filters, [], () => [], [MARKET])).toHaveLength(4)
  })

  it('offers every distinct value across the rows, ordered by label', () => {
    expect(choiceOptions(rows, MARKET)).toEqual(['JP', 'ES', 'US'])
  })

  it('describes a chip by label, counting values beyond the first three', () => {
    expect(describeChoice(only('ES', 'US'), MARKET)).toBe('Market: Spain, United States')
    expect(describeChoice(only('ES', 'US', 'JP', 'DE', 'FR'), MARKET)).toBe('Market: Spain, United States, Japan +2')
  })
})
