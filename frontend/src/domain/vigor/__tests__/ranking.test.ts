import { describe, expect, it } from 'vitest'
import {
  DEFAULT_TOP,
  competitionRanks,
  emphasisOf,
  layoutLabels,
  movingAverageRank,
  orderSeries,
  rankingView,
  subsetHistory,
  toggleHighlight,
  todayRank,
  topN,
  windowStart,
} from '../ranking'
import { historyOf } from '../testing/fixtures'

describe('competitionRanks', () => {
  it('ranks the highest Vigor first', () => {
    expect(competitionRanks([40, 90, 65])).toEqual([3, 1, 2])
  })

  it('gives equal scores the best rank and skips past them', () => {
    expect(competitionRanks([80, 70, 70, 50])).toEqual([1, 2, 2, 4])
    expect(competitionRanks([60, 60, 60])).toEqual([1, 1, 1])
  })

  it("leaves a series without Vigor unranked, and out of the others' ranks", () => {
    expect(competitionRanks([null, 70, 80, null])).toEqual([null, 2, 1, null])
    expect(competitionRanks([null, null])).toEqual([null, null])
    expect(competitionRanks([])).toEqual([])
  })
})

describe('subsetHistory', () => {
  const DATES = ['2026-12-15', '2026-12-16', '2026-12-17']
  const HISTORY = historyOf(DATES, [
    { key: '1', name: 'Tech', rank: [1, 1, 1], vigor: [90, 90, 90] },
    { key: '2', name: 'Banks', rank: [2, 3, 2], vigor: [80, 60, 75] },
    { key: '3', name: 'Energy', rank: [3, 2, 2], vigor: [70, 70, 75] },
    { key: '^GSPC', kind: 'benchmark', name: 'S&P 500', rank: [4, null, 4], vigor: [50, null, 50] },
  ])

  it('keeps only the given series, in history order, and re-ranks them 1…N each day', () => {
    const sub = subsetHistory(HISTORY, new Set(['basket:3', 'basket:2']))
    expect(sub.dates).toEqual(DATES)
    expect(sub.series.map((s) => s.name)).toEqual(['Banks', 'Energy'])
    expect(sub.series.map((s) => s.rank)).toEqual([
      [1, 2, 1],
      [2, 1, 1],
    ])
    expect(sub.series[0].vigor).toEqual([80, 60, 75])
  })

  it('shares the best rank on ties and leaves days without Vigor unranked', () => {
    const sub = subsetHistory(HISTORY, new Set(['basket:2', 'basket:3', 'benchmark:^GSPC']))
    expect(sub.series.map((s) => [s.name, s.rank])).toEqual([
      ['Banks', [1, 2, 1]],
      ['Energy', [2, 1, 1]],
      ['S&P 500', [3, null, 3]],
    ])
  })

  it('tells kinds apart: a Basket id never matches a Benchmark', () => {
    expect(subsetHistory(HISTORY, new Set(['basket:^GSPC', 'benchmark:1'])).series).toEqual([])
  })

  it('reproduces the server ranks when every series is kept', () => {
    const all = new Set(HISTORY.series.map((s) => `${s.kind}:${s.key}`))
    expect(subsetHistory(HISTORY, all).series.map((s) => s.rank)).toEqual(HISTORY.series.map((s) => s.rank))
  })
})

/** `n` consecutive calendar days ending on 2026-12-17. */
function days(n: number): string[] {
  const end = Date.UTC(2026, 11, 17)
  return Array.from({ length: n }, (_, i) => new Date(end - (n - 1 - i) * 86_400_000).toISOString().slice(0, 10))
}

describe('windowStart', () => {
  it('goes back whole months from the last day', () => {
    expect(windowStart('2026-12-17', '1M')).toBe('2026-11-17')
    expect(windowStart('2026-12-17', '3M')).toBe('2026-09-17')
    expect(windowStart('2026-12-17', '6M')).toBe('2026-06-17')
    expect(windowStart('2026-12-17', '1Y')).toBe('2025-12-17')
  })

  it('clamps to the end of a shorter month and crosses years', () => {
    expect(windowStart('2026-05-31', '3M')).toBe('2026-02-28')
    expect(windowStart('2026-02-15', '6M')).toBe('2025-08-15')
  })
})

describe('todayRank and movingAverageRank', () => {
  it("reads today's rank from the last day", () => {
    expect(todayRank([3, 2, 1])).toBe(1)
    expect(todayRank([3, 2, null])).toBeNull()
    expect(todayRank([])).toBeNull()
  })

  it('averages the last 20 ranks, skipping unranked days', () => {
    const ranks = [...Array(10).fill(9), ...Array(20).fill(2)]
    expect(movingAverageRank(ranks)).toBe(2)
    expect(movingAverageRank([...Array(10).fill(1), ...Array(10).fill(3)])).toBe(2)
    expect(movingAverageRank([1, null, 3])).toBe(2)
    expect(movingAverageRank([null, null])).toBeNull()
  })
})

describe('rank ordering', () => {
  // B leads today, but A led for most of the last 20 days.
  const dates = days(25)
  const history = historyOf(dates, [
    { key: 'A', rank: [...Array(24).fill(1), 2] },
    { key: 'B', rank: [...Array(24).fill(2), 1] },
    { key: 'C', rank: Array(25).fill(3) },
    { key: 'D', rank: [...Array(24).fill(4), null] },
  ])

  it("orders by today's rank, unranked today last", () => {
    const view = rankingView(history, '3M', 'today')
    expect(view.ranked.map((s) => s.name)).toEqual(['B', 'A', 'C', 'D'])
    expect(view.ranked[0].todayRank).toBe(1)
  })

  it("orders by the rank's 20-day moving average", () => {
    const view = rankingView(history, '3M', 'ma20')
    expect(view.ranked.map((s) => s.name)).toEqual(['A', 'B', 'C', 'D'])
    expect(view.ranked[0].maRank).toBeCloseTo((19 * 1 + 2) / 20)
    expect(view.ranked[1].maRank).toBeCloseTo((19 * 2 + 1) / 20)
  })

  it('breaks ties by the other ordering, then by name', () => {
    const tied = [
      { name: 'Zeta', todayRank: 2, maRank: 3 },
      { name: 'Alpha', todayRank: 2, maRank: 3 },
      { name: 'Beta', todayRank: 2, maRank: 1.5 },
    ]
    expect(orderSeries(tied, 'today').map((s) => s.name)).toEqual(['Beta', 'Alpha', 'Zeta'])
  })
})

describe('rankingView', () => {
  it('keeps only the window, but averages over the whole history', () => {
    // 40 days; the 1M window holds the last 31 (2026-11-17 to 2026-12-17).
    const dates = days(40)
    const history = historyOf(dates, [{ key: 'A', rank: [...Array(20).fill(5), ...Array(20).fill(1)] }])
    const view = rankingView(history, '1M', 'today')
    expect(view.dates[0]).toBe('2026-11-17')
    expect(view.dates).toHaveLength(31)
    expect(view.ranked[0].rank).toHaveLength(31)
    expect(view.ranked[0].vigor).toHaveLength(31)
    expect(view.ranked[0].maRank).toBe(1)
  })

  it('sets apart the series never ranked in the window', () => {
    const dates = days(3)
    const history = historyOf(dates, [
      { key: 'A', rank: [1, 1, 1] },
      { key: 'New', rank: [null, null, null], through: null },
    ])
    const view = rankingView(history, '3M', 'today')
    expect(view.ranked.map((s) => s.name)).toEqual(['A'])
    expect(view.unranked.map((s) => s.name)).toEqual(['New'])
  })

  it('tells Baskets and Benchmarks with the same key apart', () => {
    const history = historyOf(days(1), [
      { key: '1', rank: [1] },
      { key: '1', kind: 'benchmark', rank: [2] },
    ])
    expect(rankingView(history, '3M', 'today').ranked.map((s) => s.id)).toEqual(['basket:1', 'benchmark:1'])
  })
})

describe('topN', () => {
  it('shows the top 10 until "show more"', () => {
    const items = Array.from({ length: 14 }, (_, i) => i)
    expect(topN(items, DEFAULT_TOP)).toEqual([0, 1, 2, 3, 4, 5, 6, 7, 8, 9])
    expect(topN(items, null)).toHaveLength(14)
    expect(topN([1, 2], DEFAULT_TOP)).toEqual([1, 2])
  })
})

describe('highlight state', () => {
  it('highlights several and un-highlights on a second click', () => {
    let h = toggleHighlight([], 'basket:1')
    h = toggleHighlight(h, 'benchmark:^GSPC')
    expect(h).toEqual(['basket:1', 'benchmark:^GSPC'])
    h = toggleHighlight(h, 'basket:1')
    expect(h).toEqual(['benchmark:^GSPC'])
  })

  it('stands the highlighted out and dims the rest', () => {
    const shown = ['a', 'b', 'c']
    expect(emphasisOf([], shown, 'a')).toBe('normal')
    expect(emphasisOf(['a', 'c'], shown, 'a')).toBe('highlighted')
    expect(emphasisOf(['a', 'c'], shown, 'b')).toBe('dimmed')
  })

  it('ignores highlighted series that are not shown', () => {
    expect(emphasisOf(['hidden'], ['a', 'b'], 'a')).toBe('normal')
  })
})

describe('layoutLabels', () => {
  it('keeps names at their line ends when they fit', () => {
    expect(layoutLabels([10, 50, 90], 18, 0, 100)).toEqual([10, 50, 90])
  })

  it('pushes tied or crowded names apart in order', () => {
    expect(layoutLabels([10, 10, 20], 18, 0, 100)).toEqual([10, 28, 46])
  })

  it('pulls names back up from the bottom', () => {
    expect(layoutLabels([90, 95, 100], 18, 0, 100)).toEqual([64, 82, 100])
  })
})
