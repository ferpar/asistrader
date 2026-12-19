import { afterEach, beforeEach, describe, it, expect, vi } from 'vitest'
import { fireEvent, render, screen, within } from '@testing-library/react'
import { observable } from '@legendapp/state'
import { ContainerProvider } from '../../../container/ContainerContext'
import type { AppContainer } from '../../../container/types'
import { emptyConvictionStore } from '../../../domain/conviction/testing/InMemoryConvictionRepository'
import { buildTickerIndicators } from '../../../domain/radar/indicatorBuild'
import type { RankingRow } from '../../../domain/basket/types'
import type { AssetClassSubtotal, Holding } from '../../../domain/portfolio/types'
import { Decimal } from '../../../domain/shared/Decimal'
import { HoldingsTable } from '../../../pages/Portfolio/HoldingsTable'
import { FilteredBasketRankingTable } from '../../../pages/Baskets/testing/FilteredBasketRankingTable'
import { BasketMembersTable } from '../../../pages/Baskets/BasketMembersTable'
import { SORT_BAR_HINT } from '../SortBar'

const container = {
  indicatorStore: { indicators$: observable([]), loading$: observable(false) },
  routerStore: { navigate: vi.fn() },
  convictionStore: emptyConvictionStore(),
  vigorStore: { vigor$: observable({}), loading$: observable(false) },
  tickerStore: { tickers$: observable([]) },
} as unknown as AppContainer

function holding(ticker: string, value: number, assetClass: Holding['assetClass']): Holding {
  return {
    ticker,
    name: null,
    currency: 'USD',
    units: Decimal.from(1),
    cost: Decimal.from(100),
    value: Decimal.from(value),
    weight: null,
    unrealizedGain: Decimal.from(value - 100),
    unrealizedGainPct: null,
    lastPrice: Decimal.from(value),
    lastPriceDate: new Date('2024-02-05T00:00:00'),
    assetClass,
    assetClassOverride: null,
    weightedDaysOpen: 100,
    xirr: null,
    lots: [],
    baskets: [],
  }
}

function group(assetClass: AssetClassSubtotal['assetClass'], tickers: string[]): AssetClassSubtotal {
  return {
    assetClass,
    count: tickers.length,
    invested: Decimal.from(0),
    portfolioValue: Decimal.from(0),
    unrealizedGain: Decimal.from(0),
    unrealizedGainPct: null,
    weightedDaysOpen: null,
    weight: null,
    tickers,
  }
}

const curated = (id: number, name: string, memberCount: number): RankingRow => ({
  kind: 'curated',
  id,
  name,
  memberCount,
  markets: { known: [], unknown: memberCount },
  indicators: buildTickerIndicators(`B${id}`, [], null),
  description: null,
  style: null,
})

/** Each table, its storage key, its default sort as the bar shows it, and a column to sort by. */
const TABLES = [
  {
    name: 'Holdings',
    key: 'holdings',
    defaultLevels: [] as string[],
    column: 'Value',
    table: () => (
      <ContainerProvider container={container}>
        <HoldingsTable
          holdings={[holding('SPY', 300, 'etf'), holding('QQQ', 200, 'etf')]}
          assetClasses={[group('etf', ['SPY', 'QQQ'])]}
          currency="USD"
          yearlyTarget={0.3}
          onOverride={async () => {}}
        />
      </ContainerProvider>
    ),
  },
  {
    name: 'Basket ranking',
    key: 'basketRanking',
    defaultLevels: ['Momentum ▼'],
    column: 'Members',
    table: () => <FilteredBasketRankingTable rows={[curated(1, 'Tech', 3)]} onOpen={() => {}} />,
  },
  {
    name: 'Basket members',
    key: 'basketMembers',
    defaultLevels: ['Momentum ▼'],
    column: 'Held in',
    table: () => (
      <ContainerProvider container={container}>
        <BasketMembersTable yearlyTarget={0.3} members={[{ symbol: 'AAPL', name: null, heldIn: [] }]} onOpenPortfolio={() => {}} />
      </ContainerProvider>
    ),
  },
]

const bar = () => screen.getByRole('group', { name: 'Sort order' })
/** The bar's levels in priority order, as their chips read (e.g. "Momentum ▼"). */
const levels = () =>
  within(bar())
    .queryAllByRole('button', { name: /: flip$/ })
    .map((b) => b.textContent)
const header = (label: string) =>
  screen.getAllByRole('columnheader').find((th) => th.textContent?.startsWith(label)) as HTMLElement
const click = (label: string, shiftKey = false) => fireEvent.click(header(label), { shiftKey })
/** The header's indicator: arrow plus priority number, e.g. "▲2". */
const indicator = (label: string) => header(label).textContent!.slice(label.length)

beforeEach(() => localStorage.clear())
afterEach(() => {
  vi.restoreAllMocks()
})

describe.each(TABLES)('$name sort bar', ({ key, defaultLevels, column, table }) => {
  it('shows the default sort and the shift-click hint', () => {
    render(table())
    expect(levels()).toEqual(defaultLevels)
    expect(within(bar()).getByText(SORT_BAR_HINT)).toBeTruthy()
  })

  it('follows header clicks and shift-clicks, and drops the hint past one level', () => {
    render(table())
    click(column)
    expect(levels()).toEqual([`${column} ▲`])
    expect(within(bar()).getByText(SORT_BAR_HINT)).toBeTruthy()

    click('RSI', true)
    click('RSI', true)
    expect(levels()).toEqual([`${column} ▲`, 'RSI ▼'])
    expect(bar().textContent).toContain(`${column} ▲`)
    expect(within(bar()).queryByText(SORT_BAR_HINT)).toBeNull()
  })

  it('saves the order for this table across a remount', () => {
    const first = render(table())
    click(column)
    click('RSI', true)
    expect(JSON.parse(localStorage.getItem(`asistrader:table:${key}:sort`)!)).toEqual([
      { key: expect.any(String), dir: 'asc' },
      { key: 'rsi', dir: 'asc' },
    ])
    first.unmount()

    render(table())
    expect(levels()).toEqual([`${column} ▲`, 'RSI ▲'])
    expect(indicator('RSI')).toBe('▲2')
  })

  it('starts from the default when the saved order is invalid', () => {
    localStorage.setItem(`asistrader:table:${key}:sort`, '[{"key":"nope","dir":"asc"}]')
    render(table())
    expect(levels()).toEqual(defaultLevels)
  })

  it('starts from the default, and still sorts, when storage is unavailable', () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('denied')
    })
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('denied')
    })
    render(table())
    expect(levels()).toEqual(defaultLevels)
    click(column)
    expect(levels()).toEqual([`${column} ▲`])
  })
})

describe('Sort bar editing the Basket ranking', () => {
  const ROWS = [curated(1, 'Alpha', 3), curated(2, 'Beta', 1), curated(3, 'Gamma', 3)]
  const order = () =>
    screen
      .getAllByRole('row')
      .slice(1)
      .map((row) => (row as HTMLTableRowElement).cells[0].textContent)
  const chipButton = (name: string) => within(bar()).getByRole('button', { name })

  /** Members ▲ › Basket ▲: Beta (1), then Alpha and Gamma (3) by name. */
  function renderSorted() {
    render(<FilteredBasketRankingTable rows={ROWS} onOpen={() => {}} />)
    click('Members')
    click('Basket', true)
    expect(levels()).toEqual(['Members ▲', 'Basket ▲'])
    expect(order()).toEqual(['Beta', 'Alpha', 'Gamma'])
  }

  it('flips a level when its chip is clicked', () => {
    renderSorted()
    fireEvent.click(chipButton('Basket, ascending: flip'))
    expect(levels()).toEqual(['Members ▲', 'Basket ▼'])
    expect(order()).toEqual(['Beta', 'Gamma', 'Alpha'])
    expect(indicator('Basket')).toBe('▼2')
    expect(header('Basket').getAttribute('aria-sort')).toBe('descending')
  })

  it('moves a level up and down the priority', () => {
    renderSorted()
    expect(chipButton('Move Members up the sort')).toBeDisabled()
    expect(chipButton('Move Basket down the sort')).toBeDisabled()

    fireEvent.click(chipButton('Move Basket up the sort'))
    expect(levels()).toEqual(['Basket ▲', 'Members ▲'])
    expect(order()).toEqual(['Alpha', 'Beta', 'Gamma'])
    expect(indicator('Basket')).toBe('▲1')
    expect(indicator('Members')).toBe('▲2')

    fireEvent.click(chipButton('Move Basket down the sort'))
    expect(levels()).toEqual(['Members ▲', 'Basket ▲'])
    expect(order()).toEqual(['Beta', 'Alpha', 'Gamma'])
  })

  it('removes a level with ×, bringing the hint back', () => {
    renderSorted()
    fireEvent.click(chipButton('Remove Members from the sort'))
    expect(levels()).toEqual(['Basket ▲'])
    expect(order()).toEqual(['Alpha', 'Beta', 'Gamma'])
    expect(indicator('Members')).toBe('')
    expect(indicator('Basket')).toBe('▲') // no priority number with one level
    expect(within(bar()).getByText(SORT_BAR_HINT)).toBeTruthy()

    fireEvent.click(chipButton('Remove Basket from the sort'))
    expect(levels()).toEqual([])
    expect(within(bar()).getByText('none')).toBeTruthy()
  })
})

describe('Sort bar on grouped Holdings', () => {
  it('sorts within each Asset Class group', () => {
    render(
      <ContainerProvider container={container}>
        <HoldingsTable
          holdings={[
            holding('SPY', 300, 'etf'),
            holding('AAPL', 500, 'domestic_stock'),
            holding('QQQ', 200, 'etf'),
            holding('MSFT', 100, 'domestic_stock'),
          ]}
          assetClasses={[group('domestic_stock', ['AAPL', 'MSFT']), group('etf', ['SPY', 'QQQ'])]}
          currency="USD"
          yearlyTarget={0.3}
          onOverride={async () => {}}
        />
      </ContainerProvider>,
    )
    const groups = () =>
      Array.from(document.querySelectorAll('tbody')).map((tbody) =>
        Array.from(tbody.querySelectorAll('strong')).map((el) => el.textContent),
      )

    click('Value')
    expect(groups()).toEqual([
      ['MSFT', 'AAPL'],
      ['QQQ', 'SPY'],
    ])
    fireEvent.click(within(bar()).getByRole('button', { name: 'Value, ascending: flip' }))
    expect(groups()).toEqual([
      ['AAPL', 'MSFT'],
      ['SPY', 'QQQ'],
    ])
  })
})
