import { afterEach, beforeEach, describe, it, expect, vi } from 'vitest'
import { fireEvent, render, screen, within } from '@testing-library/react'
import { observable } from '@legendapp/state'
import { ContainerProvider } from '../../../container/ContainerContext'
import type { AppContainer } from '../../../container/types'
import { emptyConvictionStore } from '../../../domain/conviction/testing/InMemoryConvictionRepository'
import { buildTickerIndicators } from '../../../domain/radar/indicatorBuild'
import { HoldingsTable } from '../../../pages/Portfolio/HoldingsTable'
import { FilteredBasketRankingTable } from '../../../pages/Baskets/testing/FilteredBasketRankingTable'
import { BasketMembersTable } from '../../../pages/Baskets/BasketMembersTable'

const container = {
  indicatorStore: { indicators$: observable([]), loading$: observable(false) },
  routerStore: { navigate: vi.fn() },
  convictionStore: emptyConvictionStore(),
  vigorStore: { vigor$: observable({}), loading$: observable(false) },
  tickerStore: { tickers$: observable([]) },
} as unknown as AppContainer

/** Each table with its toolbar label and the storage key its toggles are saved under. */
const TABLES = [
  {
    name: 'Holdings',
    label: 'Holdings table options',
    key: 'holdings',
    table: () => (
      <ContainerProvider container={container}>
        <HoldingsTable holdings={[]} assetClasses={[]} currency="USD" yearlyTarget={0.3} onOverride={async () => {}} />
      </ContainerProvider>
    ),
  },
  {
    name: 'Basket ranking',
    label: 'Basket ranking options',
    key: 'basketRanking',
    table: () => (
      <FilteredBasketRankingTable
        rows={[
          {
            kind: 'curated',
            id: 1,
            name: 'Tech',
            memberCount: 3,
            markets: { known: [], unknown: 3 },
            indicators: buildTickerIndicators('B1', [], null),
            description: null,
            style: null,
          },
        ]}
        onOpen={() => {}}
      />
    ),
  },
  {
    name: 'Basket members',
    label: 'Basket members options',
    key: 'basketMembers',
    table: () => (
      <ContainerProvider container={container}>
        <BasketMembersTable yearlyTarget={0.3} members={[{ symbol: 'AAPL', name: null, heldIn: [] }]} onOpenPortfolio={() => {}} />
      </ContainerProvider>
    ),
  },
]

const toggle = (toolbar: HTMLElement, label: string) =>
  within(toolbar).getByLabelText(label) as HTMLInputElement
/** The table's scrolling box. */
const box = () => screen.getByRole('table').parentElement as HTMLElement
/** The first header cell: the docked name/ticker column. */
const corner = () => screen.getAllByRole('columnheader')[0]

describe.each(TABLES)('$name table toolbar', ({ label, key, table }) => {
  beforeEach(() => localStorage.clear())
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('shows Dock header and Dock columns, both on by default', () => {
    render(table())
    const toolbar = screen.getByRole('group', { name: label })
    expect(toggle(toolbar, 'Dock header').checked).toBe(true)
    expect(toggle(toolbar, 'Dock columns').checked).toBe(true)
    expect(box().className).toContain('dockHeader')
    expect(corner().className).toContain('pinned')
  })

  it('undocks the header and the columns when they are turned off', () => {
    render(table())
    const toolbar = screen.getByRole('group', { name: label })
    fireEvent.click(toggle(toolbar, 'Dock header'))
    fireEvent.click(toggle(toolbar, 'Dock columns'))
    expect(box().className).not.toContain('dockHeader')
    expect(corner().className).not.toContain('pinned')
  })

  it('saves both toggles for this table across a remount', () => {
    const first = render(table())
    fireEvent.click(toggle(screen.getByRole('group', { name: label }), 'Dock header'))
    expect(localStorage.getItem(`asistrader:table:${key}:dockHeader`)).toBe('0')
    expect(localStorage.getItem(`asistrader:table:${key}:dockColumns`)).toBe('1')
    first.unmount()

    render(table())
    const toolbar = screen.getByRole('group', { name: label })
    expect(toggle(toolbar, 'Dock header').checked).toBe(false)
    expect(toggle(toolbar, 'Dock columns').checked).toBe(true)
  })

  it('uses the defaults without errors when storage is unavailable', () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('denied')
    })
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('denied')
    })
    render(table())
    const toolbar = screen.getByRole('group', { name: label })
    expect(toggle(toolbar, 'Dock header').checked).toBe(true)
    expect(toggle(toolbar, 'Dock columns').checked).toBe(true)
    fireEvent.click(toggle(toolbar, 'Dock columns'))
    expect(toggle(toolbar, 'Dock columns').checked).toBe(false)
  })
})
