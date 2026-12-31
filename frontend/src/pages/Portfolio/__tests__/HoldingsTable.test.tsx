import { afterEach, beforeEach, describe, it, expect, vi } from 'vitest'
import { fireEvent, render, screen, within } from '@testing-library/react'
import { observable } from '@legendapp/state'
import { HoldingsTable } from '../HoldingsTable'
import { ContainerProvider } from '../../../container/ContainerContext'
import type { AppContainer } from '../../../container/types'
import { emptyConvictionStore } from '../../../domain/conviction/testing/InMemoryConvictionRepository'
import { Decimal } from '../../../domain/shared/Decimal'
import type { AssetClassSubtotal, Holding, Lot } from '../../../domain/portfolio/types'
import { buildTickerIndicators } from '../../../domain/radar/indicatorBuild'
import type { TickerIndicators } from '../../../domain/radar/types'
import type { Vigor } from '../../../domain/vigor/types'
import { vigorOf } from '../../../domain/vigor/testing/fixtures'

function lot(
  date: string,
  units: number,
  buyPrice: number,
  cost: number,
  value: number,
  xirr: number | null = null,
): Lot {
  return {
    date: new Date(`${date}T00:00:00`),
    units: Decimal.from(units),
    buyPrice: Decimal.from(buyPrice),
    cost: Decimal.from(cost),
    value: Decimal.from(value),
    unrealizedGain: Decimal.from(value - cost),
    unrealizedGainPct: (value - cost) / cost,
    daysOpen: 100,
    xirr,
  }
}

function holding(ticker: string, lots: Lot[], xirr: number | null = null): Holding {
  const sum = (pick: (l: Lot) => Decimal) =>
    lots.reduce((acc, l) => acc.plus(pick(l)), Decimal.from(0))
  const cost = sum((l) => l.cost)
  const value = sum((l) => l.value)
  return {
    ticker,
    name: null,
    currency: 'USD',
    units: sum((l) => l.units),
    cost,
    value,
    weight: null,
    unrealizedGain: value.minus(cost),
    unrealizedGainPct: null,
    lastPrice: Decimal.from(150),
    lastPriceDate: new Date('2024-02-05T00:00:00'),
    assetClass: 'etf',
    assetClassOverride: null,
    weightedDaysOpen: 100,
    xirr,
    lots,
    baskets: [],
  }
}

// SPY: 5 left of a 100 Buy (cost 505) and a whole 120 Buy (cost 1200).
const SPY = holding(
  'SPY',
  [lot('2024-01-02', 5, 100, 505, 750, 0.4321), lot('2024-02-01', 10, 120, 1200, 1500, null)],
  0.1234,
)
const QQQ = holding('QQQ', [lot('2024-01-02', 2, 400, 800, 900, 0.05)], 0.05)
const IWM = holding('IWM', [lot('2024-01-20', 1, 200, 200, 210, null)], null)

const ETF_GROUP: AssetClassSubtotal = {
  assetClass: 'etf',
  count: 2,
  invested: Decimal.from(2505),
  portfolioValue: Decimal.from(3150),
  unrealizedGain: Decimal.from(645),
  unrealizedGainPct: null,
  weightedDaysOpen: 100,
  weight: 1,
  tickers: ['SPY', 'QQQ'],
}

function renderTable(
  holdings: Holding[] = [SPY, QQQ],
  assetClasses: AssetClassSubtotal[] = [ETF_GROUP],
  vigor: Record<string, Vigor> = {},
) {
  const container = {
    vigorStore: { vigor$: observable(vigor), loading$: observable(false) },
    indicatorStore: { indicators$: observable([]), loading$: observable(false) },
    routerStore: { navigate: vi.fn() },
    convictionStore: emptyConvictionStore(),
    tickerStore: { tickers$: observable([]) },
  } as unknown as AppContainer
  return render(
    <ContainerProvider container={container}>
      <HoldingsTable
        holdings={holdings}
        assetClasses={assetClasses}
        currency="USD"
        yearlyTarget={0.3}
        onOverride={vi.fn(async () => {})}
      />
    </ContainerProvider>,
  )
}

/** The columns a row spans, counting colSpan. */
const columns = (row: HTMLElement) =>
  Array.from(row.querySelectorAll('td')).reduce((n, td) => n + td.colSpan, 0)

const rowOf = (text: string) => screen.getByText(text).closest('tr') as HTMLElement

describe('HoldingsTable Lot breakdown', () => {
  // The dock toggles are saved in localStorage; start each test from the defaults.
  beforeEach(() => localStorage.clear())

  it("shows the date of each Holding's close, highlighted once it's stale", () => {
    renderTable()
    // Priced at a close of February 2024.
    const date = within(rowOf('SPY')).getByTitle('Stale: no newer price stored since 2024-02-05')
    expect(date).toHaveTextContent('5 Feb 2024')
    expect(date).toHaveAttribute('data-stale', 'true')
  })

  it('only offers to expand a Holding with two or more Lots', () => {
    renderTable()

    expect(screen.getByRole('button', { name: 'Show the 2 Lots of SPY' })).toBeTruthy()
    expect(screen.queryByRole('button', { name: /Lots of QQQ/ })).toBeNull()
    expect(screen.queryByText(/^Lot /)).toBeNull()
  })

  it('expands one sub-row per Lot beneath the Holding, and collapses again', () => {
    renderTable()
    fireEvent.click(screen.getByRole('button', { name: 'Show the 2 Lots of SPY' }))

    const first = rowOf('Lot 2024-01-02')
    const second = rowOf('Lot 2024-02-01')
    expect(rowOf('SPY').nextElementSibling).toBe(first)
    expect(first.nextElementSibling).toBe(second)
    expect(within(first).getByText('$505')).toBeTruthy()
    expect(within(first).getByText('$750')).toBeTruthy()
    expect(within(first).getByTitle('Buy price').textContent).toContain('100')
    expect(within(second).getByText('$1,200')).toBeTruthy()
    expect(within(second).getByTitle('Buy price').textContent).toContain('120')

    fireEvent.click(screen.getByRole('button', { name: 'Hide the 2 Lots of SPY' }))
    expect(screen.queryByText(/^Lot /)).toBeNull()
  })

  it('lines the sub-rows up with the Holding columns, docked or not', () => {
    renderTable()
    fireEvent.click(screen.getByRole('button', { name: 'Show the 2 Lots of SPY' }))

    for (const docked of [true, false]) {
      if (!docked) fireEvent.click(screen.getByLabelText('Dock columns'))
      const holdingRow = rowOf('SPY')
      const lotRow = rowOf('Lot 2024-01-02')
      expect(columns(lotRow)).toBe(columns(holdingRow))
      // The pinned leading cells stay pinned (or not) with the Holding's.
      const pinned = (row: HTMLElement) =>
        Array.from(row.querySelectorAll('td')).map((td) => td.className.includes('pinned'))
      expect(pinned(lotRow).slice(0, 2)).toEqual(pinned(holdingRow).slice(0, 2))
      expect(pinned(lotRow)[0]).toBe(docked)
    }
  })
})

/** The text of `row`'s cell in the column headed `header`. */
function cellUnder(row: HTMLElement, header: string): string {
  const headers = Array.from(document.querySelectorAll('thead th'))
  const index = headers.findIndex((th) => th.textContent?.startsWith(header))
  let column = 0
  for (const td of Array.from(row.querySelectorAll('td'))) {
    if (column === index) return td.textContent ?? ''
    column += td.colSpan
    if (column > index) return ''
  }
  return ''
}

describe('HoldingsTable Vigor', () => {
  beforeEach(() => localStorage.clear())

  const vigorHeader = () =>
    Array.from(document.querySelectorAll('thead th')).find((th) => th.textContent?.startsWith('Vigor')) as HTMLElement
  const order = () => Array.from(document.querySelectorAll('tbody tr strong')).map((el) => el.textContent)

  it('shows each Holding its Vigor, — when not scored, blank on Lots and subtotals', () => {
    renderTable([SPY, QQQ, IWM], [ETF_GROUP], { SPY: vigorOf(64), QQQ: vigorOf(18) })
    expect(cellUnder(rowOf('SPY'), 'Vigor')).toBe('64')
    expect(cellUnder(rowOf('QQQ'), 'Vigor')).toBe('18')
    expect(cellUnder(rowOf('IWM'), 'Vigor')).toBe('—')
    fireEvent.click(screen.getByRole('button', { name: 'Show the 2 Lots of SPY' }))
    expect(cellUnder(rowOf('Lot 2024-01-02'), 'Vigor')).toBe('')
  })

  it('sorts by Vigor, unscored last either way', () => {
    renderTable([IWM, QQQ, SPY], [ETF_GROUP], { SPY: vigorOf(64), QQQ: vigorOf(18) })
    fireEvent.click(vigorHeader())
    expect(order()).toEqual(['QQQ', 'SPY', 'IWM'])
    fireEvent.click(vigorHeader())
    expect(order()).toEqual(['SPY', 'QQQ', 'IWM'])
  })
})

describe('HoldingsTable XIRR', () => {
  // The sort order is saved in localStorage; start each test unsorted.
  beforeEach(() => localStorage.clear())

  it('shows each Holding and Lot its own XIRR, — when null, blank on subtotals', () => {
    renderTable([SPY, QQQ, IWM])
    fireEvent.click(screen.getByRole('button', { name: 'Show the 2 Lots of SPY' }))

    expect(cellUnder(rowOf('SPY'), 'XIRR')).toBe('12.34%')
    expect(cellUnder(rowOf('QQQ'), 'XIRR')).toBe('5.00%')
    expect(cellUnder(rowOf('IWM'), 'XIRR')).toBe('—')
    expect(cellUnder(rowOf('Lot 2024-01-02'), 'XIRR')).toBe('43.21%')
    expect(cellUnder(rowOf('Lot 2024-02-01'), 'XIRR')).toBe('—')
    expect(cellUnder(rowOf('· 2 Holdings'), 'XIRR')).toBe('')
    expect(columns(rowOf('· 2 Holdings'))).toBe(columns(rowOf('SPY')))
  })

  it('sorts Holdings by XIRR, missing values last either way', () => {
    renderTable([IWM, QQQ, SPY])
    const xirrHeader = () =>
      Array.from(document.querySelectorAll('thead th')).find((th) =>
        th.textContent?.startsWith('XIRR'),
      ) as HTMLElement
    const order = () =>
      Array.from(document.querySelectorAll('tbody tr strong')).map((el) => el.textContent)

    fireEvent.click(xirrHeader())
    const first = order()
    fireEvent.click(xirrHeader())
    const second = order()

    const ascending = first[0] === 'QQQ' ? first : second
    const descending = first[0] === 'QQQ' ? second : first
    expect(ascending).toEqual(['QQQ', 'SPY', 'IWM'])
    expect(descending).toEqual(['SPY', 'QQQ', 'IWM'])
  })
})

// Two Asset Classes, values chosen so a Value sort interleaves them:
// AAPL 900 (Domestic Stock) < SPY 2250 (ETF) < MSFT 3000 (Domestic Stock), QQQ 900 → 900.
const AAPL = { ...holding('AAPL', [lot('2024-01-02', 3, 250, 750, 800)]), assetClass: 'domestic_stock' as const }
const MSFT = { ...holding('MSFT', [lot('2024-01-02', 10, 280, 2800, 3000)]), assetClass: 'domestic_stock' as const }
const DOMESTIC_GROUP: AssetClassSubtotal = {
  ...ETF_GROUP,
  assetClass: 'domestic_stock',
  invested: Decimal.from(3550),
  portfolioValue: Decimal.from(3800),
  tickers: ['AAPL', 'MSFT'],
}
const MIXED = [SPY, AAPL, QQQ, MSFT]
const GROUPS = [DOMESTIC_GROUP, ETF_GROUP]

describe('HoldingsTable Group by Asset Class', () => {
  beforeEach(() => localStorage.clear())

  const groupToggle = () => screen.getByLabelText('Group by Asset Class') as HTMLInputElement
  const header = (label: string) =>
    Array.from(document.querySelectorAll('thead th')).find((th) =>
      th.textContent?.startsWith(label),
    ) as HTMLElement
  /** Holding tickers top to bottom. */
  const order = () =>
    Array.from(document.querySelectorAll('tbody tr strong')).map((el) => el.textContent)
  const groupRows = () => document.querySelectorAll('tbody tr[class*="subtotal"]')

  it('is in the toolbar, on by default, and saved across a remount', () => {
    const first = renderTable(MIXED, GROUPS)
    const toolbar = screen.getByRole('group', { name: 'Holdings table options' })
    expect(within(toolbar).getByLabelText('Group by Asset Class')).toBe(groupToggle())
    expect(groupToggle().checked).toBe(true)
    expect(groupRows()).toHaveLength(2)

    fireEvent.click(groupToggle())
    expect(localStorage.getItem('asistrader:table:holdings:groupByAssetClass')).toBe('0')
    first.unmount()

    renderTable(MIXED, GROUPS)
    expect(groupToggle().checked).toBe(false)
    expect(groupRows()).toHaveLength(0)
  })

  it('on: heads each group with a section row, sorting within the group', () => {
    renderTable(MIXED, GROUPS)
    // "Domestic Stock" is also an option of every Class select.
    const domestic = screen
      .getAllByText('Domestic Stock')
      .find((el) => el.tagName === 'SPAN')
      ?.closest('tr') as HTMLElement
    expect(domestic.textContent).toContain('· 2 Holdings')
    expect(domestic.className).toContain('subtotal')
    // Subtotals stay in their columns.
    expect(cellUnder(domestic, 'Cost')).toBe('$3,550')
    expect(cellUnder(domestic, 'Value')).toBe('$3,800')
    expect(columns(domestic)).toBe(columns(rowOf('SPY')))

    fireEvent.click(header('Value'))
    expect(order()).toEqual(['AAPL', 'MSFT', 'QQQ', 'SPY'])
  })

  it('on: the Class column does not sort', () => {
    renderTable(MIXED, GROUPS)
    expect(header('Class').getAttribute('aria-sort')).toBeNull()
  })

  it('off: no group rows, and a sort orders all Holdings together', () => {
    renderTable(MIXED, GROUPS)
    fireEvent.click(groupToggle())

    expect(groupRows()).toHaveLength(0)
    expect(screen.queryByText(/· \d+ Holdings?/)).toBeNull()
    expect(order()).toEqual(['SPY', 'AAPL', 'QQQ', 'MSFT'])

    fireEvent.click(header('Value'))
    expect(order()).toEqual(['AAPL', 'QQQ', 'SPY', 'MSFT'])
  })

  it('off: Class sorts by Asset Class label', () => {
    renderTable(MIXED, GROUPS)
    fireEvent.click(groupToggle())

    fireEvent.click(header('Class'))
    expect(header('Class').getAttribute('aria-sort')).toBe('ascending')
    // "Domestic Stock" before "ETF"; stable within a class.
    expect(order()).toEqual(['AAPL', 'MSFT', 'SPY', 'QQQ'])

    fireEvent.click(header('Class'))
    expect(order()).toEqual(['SPY', 'QQQ', 'AAPL', 'MSFT'])
  })

  it('drops a Class sort when grouping is turned back on', () => {
    renderTable(MIXED, GROUPS)
    fireEvent.click(groupToggle())
    fireEvent.click(header('Class'))
    fireEvent.click(header('Value'), { shiftKey: true })
    // Two sort terms: the priority badges show.
    expect(header('Value').textContent).toContain('2')

    fireEvent.click(groupToggle())
    // Only Value is left, so it carries no priority badge.
    expect(header('Value').textContent).toBe('Value▲')
    expect(order()).toEqual(['AAPL', 'MSFT', 'QQQ', 'SPY'])
  })

  it('keeps Lot sub-rows under their Holding, grouped or not', () => {
    renderTable(MIXED, GROUPS)
    fireEvent.click(screen.getByRole('button', { name: 'Show the 2 Lots of SPY' }))

    for (const grouped of [true, false]) {
      if (!grouped) fireEvent.click(groupToggle())
      fireEvent.click(header('Value'))
      const first = rowOf('Lot 2024-01-02')
      expect(rowOf('SPY').nextElementSibling).toBe(first)
      expect(first.nextElementSibling).toBe(rowOf('Lot 2024-02-01'))
      fireEvent.click(header('Value'))
      fireEvent.click(header('Value'))
    }
  })
})

describe('HoldingsTable filters', () => {
  beforeEach(() => localStorage.clear())

  const AAPL: Holding = {
    ...holding('AAPL', [lot('2024-01-02', 3, 150, 450, 600, 0.2)], 0.2),
    name: 'Apple Inc.',
    assetClass: 'domestic_stock',
  }
  const STOCK_GROUP: AssetClassSubtotal = {
    assetClass: 'domestic_stock',
    count: 1,
    invested: Decimal.from(450),
    portfolioValue: Decimal.from(600),
    unrealizedGain: Decimal.from(150),
    unrealizedGainPct: null,
    weightedDaysOpen: 100,
    weight: 0.16,
    tickers: ['AAPL'],
  }

  function measured(symbol: string, score: number | null): TickerIndicators {
    const base = buildTickerIndicators(symbol, [], null)
    return { ...base, momentum: { ...base.momentum, score } }
  }

  function renderGrouped() {
    const container = {
      indicatorStore: {
        // SPY rising, QQQ falling, AAPL not measured.
        indicators$: observable([measured('SPY', 0.08), measured('QQQ', -0.03)]),
        loading$: observable(false),
      },
      routerStore: { navigate: vi.fn() },
      convictionStore: emptyConvictionStore(),
      vigorStore: { vigor$: observable({}), loading$: observable(false) },
      tickerStore: { tickers$: observable([]) },
    } as unknown as AppContainer
    render(
      <ContainerProvider container={container}>
        <HoldingsTable
          holdings={[SPY, QQQ, AAPL]}
          assetClasses={[ETF_GROUP, STOCK_GROUP]}
          currency="USD"
          yearlyTarget={0.3}
          onOverride={vi.fn(async () => {})}
        />
      </ContainerProvider>,
    )
  }

  const tickers = () =>
    Array.from(document.querySelectorAll('tbody tr strong')).map((el) => el.textContent)
  const filterBar = () => screen.getByRole('group', { name: 'Filters' })

  function addFilter(column: string, op: '>' | '<', value: string) {
    fireEvent.click(within(filterBar()).getByRole('button', { name: '+ Filter' }))
    const editor = screen.getByRole('form', { name: 'Edit filter' })
    fireEvent.change(within(editor).getByLabelText('Filter column'), {
      target: { value: within(editor).getByRole('option', { name: column }).getAttribute('value') },
    })
    fireEvent.change(within(editor).getByLabelText('Comparison'), { target: { value: op } })
    fireEvent.change(within(editor).getByLabelText(/^Threshold/), { target: { value } })
    fireEvent.click(within(editor).getByRole('button', { name: 'Apply' }))
  }

  it('filters within each group, hides empty groups and keeps whole-group subtotals', () => {
    renderGrouped()
    const before = ['Cost', 'Value', 'Weight', 'Unrealized Gain'].map((h) =>
      cellUnder(rowOf('· 2 Holdings'), h),
    )
    expect(screen.getByText('· 1 Holding')).toBeTruthy()

    addFilter('Momentum', '>', '0')

    expect(tickers()).toEqual(['SPY'])
    // The ETF group's label counts the matches; its subtotals are still the whole group's.
    const subtotal = rowOf('· 1 of 2 Holdings')
    expect(['Cost', 'Value', 'Weight', 'Unrealized Gain'].map((h) => cellUnder(subtotal, h))).toEqual(before)
    expect(cellUnder(subtotal, 'Cost')).toBe('$2,505')
    // AAPL (not measured) doesn't match, so the Domestic Stock group is hidden.
    expect(document.querySelectorAll('tbody')).toHaveLength(1)
    expect(screen.queryByText(/· \d+ Holdings?$/)).toBeNull()
    expect(within(filterBar()).getByText('1 of 3')).toBeTruthy()
  })

  it('searches ticker or name, and offers the Holding columns as well as the measures', () => {
    renderGrouped()
    const search = screen.getByLabelText('Search ticker, name or ISIN')
    fireEvent.change(search, { target: { value: 'apple' } })
    expect(tickers()).toEqual(['AAPL'])
    expect(screen.getByText('· 1 of 1 Holding')).toBeTruthy()
    expect(screen.queryByText(/of 2 Holdings/)).toBeNull()

    fireEvent.change(search, { target: { value: '' } })
    addFilter('XIRR', '>', '10') // SPY 12.34%, AAPL 20%; QQQ 5%
    expect(tickers()).toEqual(['SPY', 'AAPL'])
    expect(screen.getByText('· 1 of 2 Holdings')).toBeTruthy()
    expect(screen.getByText('· 1 of 1 Holding')).toBeTruthy()
  })

  it('restores the groups and labels when the last filter is removed', () => {
    renderGrouped()
    addFilter('Momentum', '<', '0')
    expect(tickers()).toEqual(['QQQ'])
    fireEvent.click(screen.getByRole('button', { name: 'Remove filter Momentum < 0.00%' }))
    expect(tickers()).toEqual(['SPY', 'QQQ', 'AAPL'])
    expect(screen.getByText('· 2 Holdings')).toBeTruthy()
    expect(screen.getByText('· 1 Holding')).toBeTruthy()
  })
})

describe('HoldingsTable Target Pace', () => {
  beforeEach(() => {
    localStorage.clear()
    vi.useFakeTimers({ toFake: ['Date'] })
    // 164 days before the deadline of Holdings opened on 2026-06-01.
    vi.setSystemTime(new Date('2026-12-19T12:00:00'))
  })
  afterEach(() => {
    vi.useRealTimers()
  })

  /** 201 daily closes ending the day before today at `last`, moving `step` a day. */
  function closes(symbol: string, last: number, step: number): TickerIndicators {
    const end = Date.UTC(2026, 11, 18)
    const dated = Array.from({ length: 201 }, (_, i) => ({
      date: new Date(end - (200 - i) * 86_400_000).toISOString().slice(0, 10),
      close: last - (200 - i) * step,
    }))
    return buildTickerIndicators(symbol, dated, null)
  }

  // Each bought once at 100 on 2026-06-01: the target is 130 by 2027-06-01.
  const opened = (ticker: string) => holding(ticker, [lot('2026-06-01', 1, 100, 100, 110)])
  const HOLDINGS = ['SPY', 'QQQ', 'IWM', 'DIA', 'VTI'].map(opened)

  function renderPaced(yearlyTarget = 0.3) {
    const container = {
      indicatorStore: {
        indicators$: observable([
          closes('SPY', 110, 1), // 20 days to 130: ahead
          closes('QQQ', 110, 0.05), // 400 days: behind
          closes('IWM', 110, -0.5), // moving away: receding
          closes('DIA', 140, 0.5), // past 130: reached
          // VTI not measured
        ]),
        loading$: observable(false),
      },
      routerStore: { navigate: vi.fn() },
      convictionStore: emptyConvictionStore(),
      vigorStore: { vigor$: observable({}), loading$: observable(false) },
      tickerStore: { tickers$: observable([]) },
    } as unknown as AppContainer
    return render(
      <ContainerProvider container={container}>
        <HoldingsTable
          holdings={HOLDINGS}
          assetClasses={[ETF_GROUP]}
          currency="USD"
          yearlyTarget={yearlyTarget}
          onOverride={vi.fn(async () => {})}
        />
      </ContainerProvider>,
    )
  }

  const order = () => Array.from(document.querySelectorAll('tbody tr strong')).map((el) => el.textContent)
  const paceOf = (ticker: string) => cellUnder(rowOf(ticker), 'Target Pace')

  it('shows each Holding its Target Pace against the Yearly Target', () => {
    renderPaced()

    expect(paceOf('SPY')).toBe('ahead 144d')
    expect(paceOf('QQQ')).toBe('behind 236d')
    expect(paceOf('IWM')).toBe('receding')
    expect(paceOf('DIA')).toBe('reached')
    expect(paceOf('VTI')).toBe('—')
    const spy = Array.from(rowOf('SPY').querySelectorAll('td')).find((td) => td.textContent === 'ahead 144d')!
    expect(spy.title).toContain('Target 130 by 2027-06-01')
    expect(spy.title).toContain('average cost 100 (2026-06-01)')
  })

  it('follows the Yearly Target it is given', () => {
    renderPaced(0.5) // target 150: QQQ (+0.05/day, 800 days) further behind, DIA no longer reached
    expect(paceOf('QQQ')).toBe('behind 636d')
    expect(paceOf('DIA')).toBe('ahead 144d')
  })

  it('sorts by days ahead, reached on top and receding at the bottom, unmeasured last', () => {
    renderPaced()
    const header = Array.from(document.querySelectorAll('thead th')).find((th) =>
      th.textContent?.startsWith('Target Pace'),
    ) as HTMLElement

    fireEvent.click(header)
    expect(order()).toEqual(['IWM', 'QQQ', 'SPY', 'DIA', 'VTI'])
    fireEvent.click(header)
    expect(order()).toEqual(['DIA', 'SPY', 'QQQ', 'IWM', 'VTI'])
  })

  it('filters "is one of" on the state', () => {
    renderPaced()
    fireEvent.click(within(screen.getByRole('group', { name: 'Filters' })).getByRole('button', { name: '+ Filter' }))
    const editor = screen.getByRole('form', { name: 'Edit filter' })
    fireEvent.change(within(editor).getByLabelText('Filter column'), {
      target: { value: within(editor).getByRole('option', { name: 'Target Pace' }).getAttribute('value') },
    })
    for (const state of ['Ahead', 'Reached']) {
      fireEvent.click(within(editor).getByRole('checkbox', { name: new RegExp(state) }))
    }
    fireEvent.click(within(editor).getByRole('button', { name: 'Apply' }))

    expect(screen.getByRole('button', { name: 'Edit filter Target Pace: Ahead, Reached' })).toBeTruthy()
    expect(order()).toEqual(['SPY', 'DIA'])
  })
})


describe('HoldingsTable Exchange, Market and Asset Class', () => {
  beforeEach(() => localStorage.clear())

  // AAPL listed on NASDAQ (US), SPY on AMEX (US), SAN on BME (ES); QQQ's facts lack both.
  const SAN = {
    ...holding('SAN.MC', [lot('2024-01-02', 100, 4, 400, 450)]),
    assetClass: 'international_stock' as const,
  }
  const INTL_GROUP: AssetClassSubtotal = {
    ...ETF_GROUP,
    assetClass: 'international_stock',
    count: 1,
    tickers: ['SAN.MC'],
  }
  const TICKERS = [
    { symbol: 'AAPL', tradingViewCode: 'NASDAQ:AAPL', listingCountry: 'US' },
    { symbol: 'SPY', tradingViewCode: 'AMEX:SPY', listingCountry: 'us' },
    { symbol: 'SAN.MC', tradingViewCode: 'BME:SAN', listingCountry: 'ES' },
    { symbol: 'QQQ', tradingViewCode: null, listingCountry: null },
  ]

  function renderListed() {
    const container = {
      vigorStore: { vigor$: observable({}), loading$: observable(false) },
      indicatorStore: { indicators$: observable([]), loading$: observable(false) },
      routerStore: { navigate: vi.fn() },
      convictionStore: emptyConvictionStore(),
      tickerStore: { tickers$: observable(TICKERS) },
    } as unknown as AppContainer
    render(
      <ContainerProvider container={container}>
        <HoldingsTable
          holdings={[SPY, AAPL, QQQ, SAN]}
          assetClasses={[DOMESTIC_GROUP, ETF_GROUP, INTL_GROUP]}
          currency="USD"
          yearlyTarget={0.3}
          onOverride={vi.fn(async () => {})}
        />
      </ContainerProvider>,
    )
  }

  const header = (label: string) =>
    Array.from(document.querySelectorAll('thead th')).find((th) =>
      th.textContent?.startsWith(label),
    ) as HTMLElement
  const order = () =>
    Array.from(document.querySelectorAll('tbody tr strong')).map((el) => el.textContent)
  const filterBar = () => screen.getByRole('group', { name: 'Filters' })

  function pick(column: string, values: string[]) {
    fireEvent.click(within(filterBar()).getByRole('button', { name: '+ Filter' }))
    const editor = screen.getByRole('form', { name: 'Edit filter' })
    fireEvent.change(within(editor).getByLabelText('Filter column'), {
      target: { value: within(editor).getByRole('option', { name: column }).getAttribute('value') },
    })
    for (const v of values) fireEvent.click(within(editor).getByRole('checkbox', { name: v }))
    fireEvent.click(within(editor).getByRole('button', { name: 'Apply' }))
  }

  it('shows each Holding its Exchange and Market after the pinned columns, — when unknown', () => {
    renderListed()
    const labels = Array.from(document.querySelectorAll('thead th')).map((th) => th.textContent)
    expect(labels.slice(0, 4)).toEqual(['Ticker', 'Class', 'Exchange', 'Market'])

    expect(cellUnder(rowOf('AAPL'), 'Exchange')).toBe('NASDAQ')
    expect(cellUnder(rowOf('AAPL'), 'Market')).toBe('🇺🇸 US')
    expect(cellUnder(rowOf('SAN.MC'), 'Exchange')).toBe('BME')
    expect(cellUnder(rowOf('SAN.MC'), 'Market')).toBe('🇪🇸 ES')
    expect(within(rowOf('SAN.MC')).getByTitle('Spain')).toBeTruthy()
    expect(cellUnder(rowOf('QQQ'), 'Exchange')).toBe('—')
    expect(cellUnder(rowOf('QQQ'), 'Market')).toBe('—')
  })

  it('keeps Lot and subtotal rows in line with the Holding columns, docked or not', () => {
    renderListed()
    fireEvent.click(screen.getByRole('button', { name: 'Show the 2 Lots of SPY' }))
    for (const docked of [true, false]) {
      if (!docked) fireEvent.click(screen.getByLabelText('Dock columns'))
      expect(columns(rowOf('Lot 2024-01-02'))).toBe(columns(rowOf('SPY')))
      expect(columns(rowOf('· 1 Holding'))).toBe(columns(rowOf('SPY')))
      expect(cellUnder(rowOf('Lot 2024-01-02'), 'Exchange')).toBe('')
      expect(cellUnder(rowOf('· 1 Holding'), 'Cost')).toBe('$2,505')
    }
  })

  it('sorts by Exchange and by Market, unknown last', () => {
    renderListed()
    fireEvent.click(screen.getByLabelText('Group by Asset Class'))

    fireEvent.click(header('Exchange'))
    expect(order()).toEqual(['SPY', 'SAN.MC', 'AAPL', 'QQQ'])
    fireEvent.click(header('Market'))
    expect(order()).toEqual(['SAN.MC', 'SPY', 'AAPL', 'QQQ'])
  })

  it('filters by Exchange and by Market ("is one of"); unknown never matches', () => {
    renderListed()
    pick('Exchange', ['NASDAQ', 'BME'])
    expect(order()).toEqual(['AAPL', 'SAN.MC'])
    fireEvent.click(screen.getByRole('button', { name: /^Remove filter Exchange/ }))

    pick('Market', ['United States'])
    expect(screen.getByRole('button', { name: 'Edit filter Market: United States' })).toBeTruthy()
    expect(order()).toEqual(['AAPL', 'SPY'])
  })

  it('filters by Asset Class ("is one of")', () => {
    renderListed()
    pick('Asset Class', ['ETF', 'International Stock'])
    expect(order()).toEqual(['SPY', 'QQQ', 'SAN.MC'])
    expect(within(filterBar()).getByText('3 of 4')).toBeTruthy()
  })
})

describe('HoldingsTable Grade Map', () => {
  beforeEach(() => localStorage.clear())

  it('scrolls to the row of the Holding picked on the map, and highlights it', () => {
    const scrolled: Element[] = []
    const original = Element.prototype.scrollIntoView
    Element.prototype.scrollIntoView = function (this: Element) {
      scrolled.push(this)
    }
    try {
      const gaining = { ...SPY, unrealizedGainPct: 0.3 }
      renderTable([gaining, QQQ], [ETF_GROUP], { SPY: vigorOf(64) })
      fireEvent.click(screen.getByRole('button', { name: /^SPY, No Grade/ }))
      expect(scrolled).toEqual([rowOf('SPY')])
      expect(rowOf('SPY').className).toContain('pickedRow')
      expect(rowOf('QQQ').className).not.toContain('pickedRow')
    } finally {
      Element.prototype.scrollIntoView = original
    }
  })
})
