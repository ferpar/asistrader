import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, within } from '@testing-library/react'
import { observable } from '@legendapp/state'
import { ContainerProvider } from '../../../container/ContainerContext'
import type { AppContainer } from '../../../container/types'
import { buildTickerIndicators } from '../../../domain/radar/indicatorBuild'
import { marketsOf } from '../../../domain/basket/market'
import type { RankingRow } from '../../../domain/basket/types'
import { historyOf, vigorOf } from '../../../domain/vigor/testing/fixtures'
import { rowFiltersStorageKey } from '../../../components/table/useRowFilters'
import { BasketsPage } from '../BasketsPage'

const basket = (id: number, name: string, market: string, vigor: number): RankingRow => ({
  kind: 'curated',
  id,
  name,
  memberCount: 1,
  markets: marketsOf([market]),
  indicators: buildTickerIndicators(`B${id}`, [], null),
  description: null,
  style: null,
  vigor: vigorOf(vigor),
})

const benchmark = (symbol: string, name: string, market: string, vigor: number): RankingRow => ({
  kind: 'benchmark',
  id: symbol,
  name,
  memberCount: null,
  markets: marketsOf([market]),
  indicators: buildTickerIndicators(symbol, [], null),
  details: { description: null, market, isin: null, tradingViewCode: null },
  vigor: vigorOf(vigor),
})

/** The rows carry today's Vigor, the history's last day. */
const ROWS: RankingRow[] = [
  basket(1, 'Tech', 'US', 90),
  basket(2, 'Banks', 'ES', 60),
  basket(3, 'Energy', 'ES', 60),
  benchmark('^GSPC', 'S&P 500', 'US', 80),
]

/** BCR over 2 days: Tech leads, S&P 500 second; Banks and Energy tie today. */
const HISTORY = historyOf(
  ['2026-12-16', '2026-12-17'],
  [
    { key: '1', name: 'Tech', rank: [1, 1], vigor: [90, 90] },
    { key: '^GSPC', kind: 'benchmark', name: 'S&P 500', rank: [2, 2], vigor: [80, 80] },
    { key: '2', name: 'Banks', rank: [3, 3], vigor: [70, 60] },
    { key: '3', name: 'Energy', rank: [4, 3], vigor: [65, 60] },
  ],
)

function renderPage(rows: RankingRow[] = ROWS) {
  const container = {
    basketStore: {
      rows$: observable(rows),
      loading$: observable(false),
      error$: observable<string | null>(null),
      loadRanking: vi.fn(),
    },
    routerStore: { navigate: vi.fn() },
    fundStore: { yearlyTarget$: observable(0.3) },
    vigorRankingStore: {
      load: vi.fn(),
      ranking: () => ({ history: HISTORY, loading: false, error: null }),
    },
  } as unknown as AppContainer
  return render(
    <ContainerProvider container={container}>
      <BasketsPage basketId={null} />
    </ContainerProvider>,
  )
}

/** The BCR names, as "<today's rank><name>". */
const chartNames = () =>
  within(screen.getByRole('group', { name: 'Series' }))
    .getAllByRole('button')
    .map((b) => b.textContent)
const search = (text: string) => fireEvent.change(screen.getByRole('searchbox'), { target: { value: text } })

beforeEach(() => localStorage.clear())

describe('BCR follows the Basket ranking filters', () => {
  it('shows every Basket and Benchmark, with their own ranks, unfiltered', () => {
    renderPage()
    expect(chartNames()).toEqual(['1Tech', '2S&P 500', '3Banks', '3Energy'])
    expect(screen.queryByText(/^Showing \d+ of/)).not.toBeInTheDocument()
  })

  it('shows only the rows the filters keep, re-ranked among themselves', () => {
    renderPage()
    search('spain')
    expect(chartNames()).toEqual(['1Banks', '1Energy'])
    expect(screen.getByText('Showing 2 of 4, ranked among themselves')).toBeInTheDocument()

    // A Benchmark row is its series by symbol, a Basket row by id.
    search('united states')
    expect(chartNames()).toEqual(['1Tech', '2S&P 500'])

    search('')
    expect(chartNames()).toEqual(['1Tech', '2S&P 500', '3Banks', '3Energy'])
    expect(screen.queryByText(/^Showing \d+ of/)).not.toBeInTheDocument()
  })

  it("follows the table's saved filters on load", () => {
    localStorage.setItem(
      rowFiltersStorageKey('basketRanking'),
      JSON.stringify({ search: '', thresholds: [], choices: [{ field: 'kind', values: ['benchmark'] }] }),
    )
    renderPage()
    expect(chartNames()).toEqual(['1S&P 500'])
  })

  it("charts the history of the rows today's values let through a threshold", () => {
    localStorage.setItem(
      rowFiltersStorageKey('basketRanking'),
      JSON.stringify({ search: '', thresholds: [{ field: 'vigor', op: '>', value: 70 }], choices: [] }),
    )
    renderPage()
    expect(chartNames()).toEqual(['1Tech', '2S&P 500'])
  })

  it('keeps BCR whole until the ranking rows load', () => {
    localStorage.setItem(
      rowFiltersStorageKey('basketRanking'),
      JSON.stringify({ search: 'spain', thresholds: [], choices: [] }),
    )
    renderPage([])
    expect(chartNames()).toHaveLength(4)
  })
})
