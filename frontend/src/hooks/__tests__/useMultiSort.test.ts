import { afterEach, beforeEach, describe, it, expect, vi } from 'vitest'
import { renderHook, act } from '@testing-library/react'
import { useMultiSort, sortRows, type SortTerm } from '../useMultiSort'

type Row = { ticker: string; profit: number; days: number | null }

const ROWS: Row[] = [
  { ticker: 'BBB', profit: 100, days: 10 },
  { ticker: 'AAA', profit: 100, days: 5 },
  { ticker: 'AAA', profit: -50, days: null },
  { ticker: 'CCC', profit: 25, days: 20 },
]

const getValue = (r: Row, key: keyof Row) => r[key]

describe('sortRows', () => {
  it('returns a copy unchanged when there are no sort terms', () => {
    const out = sortRows(ROWS, [], getValue)
    expect(out).toEqual(ROWS)
    expect(out).not.toBe(ROWS)
  })

  it('sorts ascending and descending by a single column', () => {
    const asc = sortRows(ROWS, [{ key: 'profit', dir: 'asc' }], getValue)
    expect(asc.map((r) => r.profit)).toEqual([-50, 25, 100, 100])
    const desc = sortRows(ROWS, [{ key: 'profit', dir: 'desc' }], getValue)
    expect(desc.map((r) => r.profit)).toEqual([100, 100, 25, -50])
  })

  it('applies later terms as tie-breakers', () => {
    const terms: SortTerm<keyof Row>[] = [
      { key: 'profit', dir: 'desc' },
      { key: 'ticker', dir: 'asc' },
    ]
    const out = sortRows(ROWS, terms, getValue)
    // Both 100-profit rows come first, broken by ticker AAA < BBB.
    expect(out.map((r) => r.ticker)).toEqual(['AAA', 'BBB', 'CCC', 'AAA'])
  })

  it('sorts null values last regardless of direction', () => {
    const asc = sortRows(ROWS, [{ key: 'days', dir: 'asc' }], getValue)
    expect(asc[asc.length - 1].days).toBeNull()
    const desc = sortRows(ROWS, [{ key: 'days', dir: 'desc' }], getValue)
    expect(desc[desc.length - 1].days).toBeNull()
  })

  it('is stable for rows equal under every term', () => {
    const out = sortRows(ROWS, [{ key: 'profit', dir: 'desc' }], getValue)
    // The two 100-profit rows keep their original order (BBB before AAA).
    expect(out.slice(0, 2).map((r) => r.ticker)).toEqual(['BBB', 'AAA'])
  })
})

describe('useMultiSort', () => {
  it('cycles a column asc -> desc -> off on plain clicks', () => {
    const { result } = renderHook(() => useMultiSort<keyof Row>())
    act(() => result.current.toggle('profit', false))
    expect(result.current.terms).toEqual([{ key: 'profit', dir: 'asc' }])
    act(() => result.current.toggle('profit', false))
    expect(result.current.terms).toEqual([{ key: 'profit', dir: 'desc' }])
    act(() => result.current.toggle('profit', false))
    expect(result.current.terms).toEqual([])
  })

  it('replaces the sort when a different column is plain-clicked', () => {
    const { result } = renderHook(() =>
      useMultiSort<keyof Row>([{ key: 'profit', dir: 'asc' }]),
    )
    act(() => result.current.toggle('ticker', false))
    expect(result.current.terms).toEqual([{ key: 'ticker', dir: 'asc' }])
  })

  it('shift-click adds tie-breaker columns and exposes their priority', () => {
    const { result } = renderHook(() => useMultiSort<keyof Row>())
    act(() => result.current.toggle('profit', false))
    act(() => result.current.toggle('ticker', true))
    expect(result.current.terms).toEqual([
      { key: 'profit', dir: 'asc' },
      { key: 'ticker', dir: 'asc' },
    ])
    expect(result.current.priorityOf('profit')).toBe(1)
    expect(result.current.priorityOf('ticker')).toBe(2)
    expect(result.current.dirOf('ticker')).toBe('asc')
  })

  it('shift-click cycles a column out of the chain without disturbing the rest', () => {
    const { result } = renderHook(() => useMultiSort<keyof Row>())
    act(() => result.current.toggle('profit', false))
    act(() => result.current.toggle('ticker', true))
    act(() => result.current.toggle('ticker', true)) // asc -> desc
    expect(result.current.dirOf('ticker')).toBe('desc')
    act(() => result.current.toggle('ticker', true)) // desc -> removed
    expect(result.current.terms).toEqual([{ key: 'profit', dir: 'asc' }])
    expect(result.current.priorityOf('ticker')).toBe(0)
  })
})

describe('useMultiSort level edits (the sort bar)', () => {
  const chain = (): SortTerm<keyof Row>[] => [
    { key: 'profit', dir: 'desc' },
    { key: 'ticker', dir: 'asc' },
    { key: 'days', dir: 'asc' },
  ]

  it('flips one level in place', () => {
    const { result } = renderHook(() => useMultiSort<keyof Row>(chain()))
    act(() => result.current.flip('ticker'))
    expect(result.current.terms).toEqual([
      { key: 'profit', dir: 'desc' },
      { key: 'ticker', dir: 'desc' },
      { key: 'days', dir: 'asc' },
    ])
    act(() => result.current.flip('profit'))
    expect(result.current.dirOf('profit')).toBe('asc')
  })

  it('removes one level, keeping the others in order', () => {
    const { result } = renderHook(() => useMultiSort<keyof Row>(chain()))
    act(() => result.current.remove('ticker'))
    expect(result.current.terms.map((t) => t.key)).toEqual(['profit', 'days'])
    expect(result.current.priorityOf('days')).toBe(2)
  })

  it('moves a level up or down the priority, and does nothing past either end', () => {
    const { result } = renderHook(() => useMultiSort<keyof Row>(chain()))
    act(() => result.current.move('days', -1))
    expect(result.current.terms.map((t) => t.key)).toEqual(['profit', 'days', 'ticker'])
    act(() => result.current.move('profit', 1))
    expect(result.current.terms.map((t) => t.key)).toEqual(['days', 'profit', 'ticker'])
    const before = result.current.terms
    act(() => result.current.move('days', -1))
    act(() => result.current.move('ticker', 1))
    expect(result.current.terms).toBe(before)
  })
})

describe('useMultiSort persistence', () => {
  const KEYS: (keyof Row)[] = ['ticker', 'profit', 'days']
  const persist = { tableKey: 't', keys: KEYS }
  const STORAGE_KEY = 'asistrader:table:t:sort'
  const DEFAULT: SortTerm<keyof Row>[] = [{ key: 'profit', dir: 'desc' }]

  beforeEach(() => localStorage.clear())
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('starts from the default when nothing is saved, and saves nothing without persist', () => {
    const { result } = renderHook(() => useMultiSort<keyof Row>(DEFAULT, persist))
    expect(result.current.terms).toEqual(DEFAULT)
    renderHook(() => useMultiSort<keyof Row>(DEFAULT))
    expect(Object.keys(localStorage)).toEqual([STORAGE_KEY])
  })

  it('saves the order as JSON per table and restores it on remount', () => {
    const first = renderHook(() => useMultiSort<keyof Row>(DEFAULT, persist))
    act(() => first.result.current.toggle('ticker', true))
    expect(JSON.parse(localStorage.getItem(STORAGE_KEY)!)).toEqual([
      { key: 'profit', dir: 'desc' },
      { key: 'ticker', dir: 'asc' },
    ])
    first.unmount()

    const second = renderHook(() => useMultiSort<keyof Row>(DEFAULT, persist))
    expect(second.result.current.terms.map((t) => t.key)).toEqual(['profit', 'ticker'])
    const other = renderHook(() => useMultiSort<keyof Row>(DEFAULT, { tableKey: 'u', keys: KEYS }))
    expect(other.result.current.terms).toEqual(DEFAULT)
  })

  it('keeps a cleared sort cleared', () => {
    const first = renderHook(() => useMultiSort<keyof Row>(DEFAULT, persist))
    act(() => first.result.current.remove('profit'))
    first.unmount()
    expect(renderHook(() => useMultiSort<keyof Row>(DEFAULT, persist)).result.current.terms).toEqual([])
  })

  it.each([
    ['malformed JSON', '[{'],
    ['not an array', '{"key":"profit","dir":"asc"}'],
    ['an unknown column', '[{"key":"gone","dir":"asc"}]'],
    ['a bad direction', '[{"key":"profit","dir":"up"}]'],
    ['a repeated column', '[{"key":"profit","dir":"asc"},{"key":"profit","dir":"desc"}]'],
    ['a non-object level', '["profit"]'],
  ])('falls back to the default on %s', (_, raw) => {
    localStorage.setItem(STORAGE_KEY, raw)
    expect(renderHook(() => useMultiSort<keyof Row>(DEFAULT, persist)).result.current.terms).toEqual(DEFAULT)
  })

  it('falls back to the default, and still sorts, when storage throws', () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('denied')
    })
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('denied')
    })
    const { result } = renderHook(() => useMultiSort<keyof Row>(DEFAULT, persist))
    expect(result.current.terms).toEqual(DEFAULT)
    act(() => result.current.flip('profit'))
    expect(result.current.dirOf('profit')).toBe('asc')
  })
})
