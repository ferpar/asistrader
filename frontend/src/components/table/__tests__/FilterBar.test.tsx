import { beforeEach, describe, expect, it } from 'vitest'
import { fireEvent, render, screen, within } from '@testing-library/react'
import { observable } from '@legendapp/state'
import { ContainerProvider } from '../../../container/ContainerContext'
import type { AppContainer } from '../../../container/types'
import { emptyConvictionStore } from '../../../domain/conviction/testing/InMemoryConvictionRepository'
import { buildTickerIndicators } from '../../../domain/radar/indicatorBuild'
import type { TickerIndicators } from '../../../domain/radar/types'
import type { BasketMember, RankingRow } from '../../../domain/basket/types'
import { RANKING_ROW_LIMIT } from '../../../pages/Baskets/BasketRankingTable'
import { FilteredBasketRankingTable } from '../../../pages/Baskets/testing/FilteredBasketRankingTable'
import { BasketMembersTable } from '../../../pages/Baskets/BasketMembersTable'
import { rowFiltersStorageKey } from '../useRowFilters'
import { vigorOf } from '../../../domain/vigor/testing/fixtures'

function measured(symbol: string, score: number | null, rsi: number | null): TickerIndicators {
  const base = buildTickerIndicators(symbol, [], null)
  return { ...base, momentum: { ...base.momentum, score }, rsi: { ...base.rsi, latest: rsi } }
}

/**
 * Basket i (1–30): Momentum i% (so the default sort, Momentum descending,
 * lists Basket 30 first) and RSI 40 + i; Basket 31 has not been measured.
 */
const RANKING: RankingRow[] = [
  ...Array.from({ length: 30 }, (_, k) => {
    const i = k + 1
    return {
      kind: 'curated' as const,
      id: i,
      name: `Basket ${i}`,
      memberCount: 3,
      markets: { known: [], unknown: 3 },
      indicators: measured(`B${i}`, i / 100, 40 + i),
      description: null,
      style: null,
    }
  }),
  {
    kind: 'curated',
    id: 31,
    name: 'Basket 31',
    memberCount: 3,
    markets: { known: [], unknown: 3 },
    indicators: measured('B31', null, null),
    description: null,
    style: null,
  },
]

const filterBar = () => screen.getByRole('group', { name: 'Filters' })
const bodyNames = () =>
  within(screen.getAllByRole('rowgroup')[1])
    .getAllByRole('row')
    .map((r) => r.querySelector('td')!.textContent)

/** Every body row's name, after pressing "Show all" if it is offered. */
function bodyNamesAll() {
  const showAll = screen.queryByRole('button', { name: /^Show all/ })
  if (showAll) fireEvent.click(showAll)
  return bodyNames()
}

function addFilter(column: string, op: '>' | '<', value: string) {
  fireEvent.click(within(filterBar()).getByRole('button', { name: '+ Filter' }))
  editFilter(column, op, value)
}

function editFilter(column: string, op: '>' | '<', value: string) {
  const editor = screen.getByRole('form', { name: 'Edit filter' })
  fireEvent.change(within(editor).getByLabelText('Filter column'), {
    target: { value: within(editor).getByRole('option', { name: column }).getAttribute('value') },
  })
  fireEvent.change(within(editor).getByLabelText('Comparison'), { target: { value: op } })
  fireEvent.change(within(editor).getByLabelText(/^Threshold/), { target: { value } })
  fireEvent.click(within(editor).getByRole('button', { name: 'Apply' }))
}

const renderRanking = () => render(<FilteredBasketRankingTable rows={RANKING} onOpen={() => {}} />)

describe('Filter bar on the Basket ranking', () => {
  // Filters are saved in localStorage; start each test unfiltered.
  beforeEach(() => localStorage.clear())

  it('adds threshold chips that combine with AND, and shows "N of M"', () => {
    renderRanking()
    expect(within(filterBar()).queryByText(/ of 31/)).toBeNull()

    addFilter('Momentum', '>', '10') // percent: Baskets 11–30
    expect(screen.getByRole('button', { name: 'Edit filter Momentum > 10.00%' })).toBeTruthy()
    expect(within(filterBar()).getByText('20 of 31')).toBeTruthy()

    addFilter('RSI', '<', '65') // RSI 41–64: Baskets 1–24
    expect(within(filterBar()).getByText('14 of 31')).toBeTruthy()
    expect(bodyNames()).toEqual(Array.from({ length: 14 }, (_, k) => `Basket ${24 - k}`))
  })

  it('edits a chip in place and removes it', () => {
    renderRanking()
    addFilter('RSI', '<', '65')

    fireEvent.click(screen.getByRole('button', { name: 'Edit filter RSI < 65' }))
    const editor = screen.getByRole('form', { name: 'Edit filter' })
    expect((within(editor).getByLabelText('Threshold') as HTMLInputElement).value).toBe('65')
    editFilter('RSI', '>', '68')
    expect(screen.queryByRole('button', { name: /RSI < 65/ })).toBeNull()
    expect(bodyNames()).toEqual(['Basket 30', 'Basket 29'])

    fireEvent.click(screen.getByRole('button', { name: 'Remove filter RSI > 68' }))
    expect(screen.queryByRole('button', { name: /Edit filter/ })).toBeNull()
    expect(within(filterBar()).queryByText(/ of 31/)).toBeNull()
  })

  it('does not match a row with no value for the filtered measure', () => {
    renderRanking()
    addFilter('Momentum', '<', '1000')
    expect(within(filterBar()).getByText('30 of 31')).toBeTruthy()
    expect(bodyNamesAll()).not.toContain('Basket 31')
  })

  it('cancels a new chip without adding it, and only applies a number', () => {
    renderRanking()
    fireEvent.click(within(filterBar()).getByRole('button', { name: '+ Filter' }))
    const editor = screen.getByRole('form', { name: 'Edit filter' })
    expect((within(editor).getByRole('button', { name: 'Apply' }) as HTMLButtonElement).disabled).toBe(true)
    fireEvent.click(within(editor).getByRole('button', { name: 'Cancel' }))
    expect(screen.queryByRole('form', { name: 'Edit filter' })).toBeNull()
    expect(screen.queryByRole('button', { name: /Edit filter/ })).toBeNull()
  })

  it('narrows by name with the text search', () => {
    renderRanking()
    fireEvent.change(screen.getByLabelText('Search name, market or ISIN'), { target: { value: 'basket 2' } })
    expect(within(filterBar()).getByText('11 of 31')).toBeTruthy() // 2, 20–29
    expect(bodyNames()[0]).toBe('Basket 29')
  })

  it('sorts only the matching rows', () => {
    renderRanking()
    addFilter('RSI', '<', '44') // Baskets 1–3
    expect(bodyNames()).toEqual(['Basket 3', 'Basket 2', 'Basket 1'])
    fireEvent.click(screen.getByRole('columnheader', { name: /^RSI/ })) // RSI ascending
    expect(bodyNames()).toEqual(['Basket 1', 'Basket 2', 'Basket 3'])
  })

  it('caps the matching rows and counts them in "Show all"', () => {
    renderRanking()
    addFilter('Momentum', '>', '2') // Baskets 3–30: 28 rows
    expect(bodyNames()).toHaveLength(RANKING_ROW_LIMIT)
    fireEvent.click(screen.getByRole('button', { name: 'Show all 28' }))
    expect(bodyNames()).toHaveLength(28)
  })

  it('keeps the filters across a reload, per table', () => {
    const { unmount } = renderRanking()
    addFilter('RSI', '<', '65')
    fireEvent.change(screen.getByLabelText('Search name, market or ISIN'), { target: { value: 'basket 1' } })
    unmount()

    expect(JSON.parse(localStorage.getItem(rowFiltersStorageKey('basketRanking'))!)).toEqual({
      thresholds: [{ field: 'rsi', op: '<', value: 65 }],
      choices: [],
      search: 'basket 1',
    })
    renderRanking()
    expect(screen.getByRole('button', { name: 'Edit filter RSI < 65' })).toBeTruthy()
    expect((screen.getByLabelText('Search name, market or ISIN') as HTMLInputElement).value).toBe('basket 1')
    expect(within(filterBar()).getByText('11 of 31')).toBeTruthy() // 1, 10–19
    expect(localStorage.getItem(rowFiltersStorageKey('basketMembers'))).toBeNull()
  })

  it('starts unfiltered from malformed storage, and drops invalid saved filters', () => {
    localStorage.setItem(rowFiltersStorageKey('basketRanking'), '{not json')
    const { unmount } = renderRanking()
    expect(within(filterBar()).queryByText(/ of 31/)).toBeNull()
    expect(screen.getByRole('button', { name: 'Show all 31' })).toBeTruthy()
    unmount()

    localStorage.setItem(
      rowFiltersStorageKey('basketRanking'),
      JSON.stringify({
        thresholds: [
          { field: 'retired', op: '>', value: 1 },
          { field: 'rsi', op: '=', value: 1 },
          { field: 'rsi', op: '>', value: 'high' },
          { field: 'rsi', op: '>', value: 69 },
        ],
        search: ['x'],
      }),
    )
    renderRanking()
    expect(screen.getAllByRole('button', { name: /^Edit filter/ })).toHaveLength(1)
    expect(screen.getByRole('button', { name: 'Edit filter RSI > 69' })).toBeTruthy()
    expect(within(filterBar()).getByText('1 of 31')).toBeTruthy()
  })
})

describe('"Is one of" filters on the Basket ranking', () => {
  beforeEach(() => localStorage.clear())

  const base = { memberCount: 2, indicators: measured('X', 0.1, 50), description: null, style: null }
  const rows: RankingRow[] = [
    { ...base, kind: 'curated', id: 1, name: 'Spain', markets: { known: [{ code: 'ES', members: 2 }], unknown: 0 } },
    {
      ...base,
      kind: 'curated',
      id: 2,
      name: 'Power',
      markets: { known: [{ code: 'US', members: 1 }, { code: 'ES', members: 1 }], unknown: 0 },
    },
    { ...base, kind: 'personal', id: 3, name: 'Mine', markets: { known: [{ code: 'US', members: 1 }], unknown: 1 } },
    { ...base, kind: 'personal', id: 4, name: 'Unlisted', markets: { known: [], unknown: 2 } },
  ]
  const render4 = () => render(<FilteredBasketRankingTable rows={rows} onOpen={() => {}} />)

  function pick(column: string, values: string[]) {
    fireEvent.click(within(filterBar()).getByRole('button', { name: '+ Filter' }))
    const editor = screen.getByRole('form', { name: 'Edit filter' })
    fireEvent.change(within(editor).getByLabelText('Filter column'), {
      target: { value: within(editor).getByRole('option', { name: column }).getAttribute('value') },
    })
    for (const v of values) fireEvent.click(within(editor).getByRole('checkbox', { name: new RegExp(v) }))
    fireEvent.click(within(editor).getByRole('button', { name: 'Apply' }))
  }

  it('filters by Kind', () => {
    render4()
    pick('Kind', ['Personal'])
    expect(screen.getByRole('button', { name: 'Edit filter Kind: Personal' })).toBeTruthy()
    expect(bodyNames().sort()).toEqual(['Mine', 'Unlisted'])
  })

  it('keeps a Basket only when every known Market is selected', () => {
    render4()
    pick('Market', ['Spain'])
    expect(bodyNames()).toEqual(['Spain'])
    expect(within(filterBar()).getByText('1 of 4')).toBeTruthy()

    fireEvent.click(screen.getByRole('button', { name: /^Edit filter Market/ }))
    const editor = screen.getByRole('form', { name: 'Edit filter' })
    fireEvent.click(within(editor).getByRole('checkbox', { name: /United States/ }))
    fireEvent.click(within(editor).getByRole('button', { name: 'Apply' }))
    // Mine's unknown member is left out; Unlisted has no known Market
    expect(bodyNames().sort()).toEqual(['Mine', 'Power', 'Spain'])
  })

  it('offers only the Markets present, and needs one picked to apply', () => {
    render4()
    fireEvent.click(within(filterBar()).getByRole('button', { name: '+ Filter' }))
    const editor = screen.getByRole('form', { name: 'Edit filter' })
    fireEvent.change(within(editor).getByLabelText('Filter column'), { target: { value: 'market' } })
    expect(within(editor).getAllByRole('checkbox').map((c) => c.parentElement!.textContent)).toEqual([
      'Spain',
      'United States',
    ])
    expect((within(editor).getByRole('button', { name: 'Apply' }) as HTMLButtonElement).disabled).toBe(true)
  })

  it('keeps "is one of" filters across a reload', () => {
    const { unmount } = render4()
    pick('Kind', ['Curated'])
    unmount()
    expect(JSON.parse(localStorage.getItem(rowFiltersStorageKey('basketRanking'))!).choices).toEqual([
      { field: 'kind', values: ['curated'] },
    ])
    render4()
    expect(bodyNames().sort()).toEqual(['Power', 'Spain'])
  })
})

describe('Filter bar on the Basket members', () => {
  beforeEach(() => localStorage.clear())

  const members: BasketMember[] = [
    { symbol: 'AAPL', name: 'Apple Inc.', heldIn: [] },
    { symbol: 'MSFT', name: 'Microsoft', heldIn: [] },
    { symbol: 'NVDA', name: null, heldIn: [] },
  ]

  /** `tickers`: the members' facts (TradingView Code, Market); none loaded by default. */
  function renderMembers(tickers: object[] = []) {
    const container = {
      indicatorStore: {
        indicators$: observable([
          measured('AAPL', 0.05, 72),
          measured('MSFT', -0.02, 45),
          measured('NVDA', 0.2, 60),
        ]),
        loading$: observable(false),
      },
      convictionStore: emptyConvictionStore(),
      // NVDA not scored yet.
      vigorStore: {
        vigor$: observable({ AAPL: vigorOf(72), MSFT: vigorOf(31) }),
        loading$: observable(false),
      },
      tickerStore: { tickers$: observable(tickers) },
    } as unknown as AppContainer
    return render(
      <ContainerProvider container={container}>
        <BasketMembersTable yearlyTarget={0.3} members={members} onOpenPortfolio={() => {}} />
      </ContainerProvider>,
    )
  }

  const tickers = () =>
    within(screen.getAllByRole('rowgroup')[1])
      .getAllByRole('row')
      .map((r) => r.querySelector('td span')!.textContent)

  it('searches ticker or name and filters on the measures', () => {
    renderMembers()
    const search = screen.getByLabelText('Search ticker, name or ISIN')
    fireEvent.change(search, { target: { value: 'micro' } })
    expect(tickers()).toEqual(['MSFT'])
    fireEvent.change(search, { target: { value: 'nv' } })
    expect(tickers()).toEqual(['NVDA'])
    fireEvent.change(search, { target: { value: '' } })

    addFilter('Momentum', '>', '0')
    addFilter('RSI', '<', '70')
    expect(tickers()).toEqual(['NVDA'])
    expect(within(filterBar()).getByText('1 of 3')).toBeTruthy()
    expect(localStorage.getItem(rowFiltersStorageKey('basketMembers'))).not.toBeNull()
    expect(localStorage.getItem(rowFiltersStorageKey('basketRanking'))).toBeNull()
  })

  it('filters and sorts on Vigor, an unscored member never matching', () => {
    renderMembers()
    addFilter('Vigor', '>', '50')
    expect(tickers()).toEqual(['AAPL'])
    fireEvent.click(within(filterBar()).getByRole('button', { name: /^Remove filter/ }))

    // Replace the default Momentum sort: ascending, then descending; unscored last both ways.
    const header = screen.getByRole('columnheader', { name: /^Vigor/ })
    fireEvent.click(header)
    expect(tickers()).toEqual(['MSFT', 'AAPL', 'NVDA'])
    fireEvent.click(header)
    expect(tickers()).toEqual(['AAPL', 'MSFT', 'NVDA'])
  })

  // AAPL on NASDAQ (US), MSFT on BMV (Mexico); NVDA's facts lack both.
  const LISTED = [
    { symbol: 'AAPL', tradingViewCode: 'NASDAQ:AAPL', listingCountry: 'US' },
    { symbol: 'MSFT', tradingViewCode: 'BMV:MSFT', listingCountry: 'MX' },
    { symbol: 'NVDA', tradingViewCode: null, listingCountry: null },
  ]
  const cellOf = (symbol: string, header: string) => {
    const headers = screen.getAllByRole('columnheader').map((th) => th.textContent)
    const row = screen.getByText(symbol).closest('tr') as HTMLElement
    return within(row).getAllByRole('cell')[headers.findIndex((h) => h?.startsWith(header))].textContent
  }

  function pickMembers(column: string, values: string[]) {
    fireEvent.click(within(filterBar()).getByRole('button', { name: '+ Filter' }))
    const editor = screen.getByRole('form', { name: 'Edit filter' })
    fireEvent.change(within(editor).getByLabelText('Filter column'), {
      target: { value: within(editor).getByRole('option', { name: column }).getAttribute('value') },
    })
    for (const v of values) fireEvent.click(within(editor).getByRole('checkbox', { name: v }))
    fireEvent.click(within(editor).getByRole('button', { name: 'Apply' }))
  }

  it('shows Exchange and Market next to the Ticker, — when unknown', () => {
    renderMembers(LISTED)
    const headers = screen.getAllByRole('columnheader').map((th) => th.textContent)
    expect(headers.slice(0, 3)).toEqual(['Ticker', 'Exchange', 'Market'])
    expect(cellOf('AAPL', 'Exchange')).toBe('NASDAQ')
    expect(cellOf('AAPL', 'Market')).toBe('🇺🇸 US')
    expect(cellOf('MSFT', 'Exchange')).toBe('BMV')
    expect(cellOf('NVDA', 'Exchange')).toBe('—')
    expect(cellOf('NVDA', 'Market')).toBe('—')
  })

  it('sorts by Exchange and by Market, unknown last', () => {
    renderMembers(LISTED)
    fireEvent.click(screen.getByRole('columnheader', { name: /^Exchange/ }))
    expect(tickers()).toEqual(['MSFT', 'AAPL', 'NVDA'])
    fireEvent.click(screen.getByRole('columnheader', { name: /^Market/ }))
    expect(tickers()).toEqual(['MSFT', 'AAPL', 'NVDA'])
    fireEvent.click(screen.getByRole('columnheader', { name: /^Market/ }))
    expect(tickers()).toEqual(['AAPL', 'MSFT', 'NVDA'])
  })

  it('filters by Exchange and by Market ("is one of"), offering only the values present', () => {
    renderMembers(LISTED)
    pickMembers('Exchange', ['NASDAQ'])
    expect(tickers()).toEqual(['AAPL'])
    fireEvent.click(screen.getByRole('button', { name: /^Remove filter Exchange/ }))

    fireEvent.click(within(filterBar()).getByRole('button', { name: '+ Filter' }))
    const editor = screen.getByRole('form', { name: 'Edit filter' })
    fireEvent.change(within(editor).getByLabelText('Filter column'), { target: { value: 'market' } })
    expect(within(editor).getAllByRole('checkbox').map((c) => c.parentElement!.textContent)).toEqual([
      'Mexico',
      'United States',
    ])
    fireEvent.click(within(editor).getByRole('checkbox', { name: 'Mexico' }))
    fireEvent.click(within(editor).getByRole('button', { name: 'Apply' }))
    expect(tickers()).toEqual(['MSFT'])
    expect(within(filterBar()).getByText('1 of 3')).toBeTruthy()
  })
})
