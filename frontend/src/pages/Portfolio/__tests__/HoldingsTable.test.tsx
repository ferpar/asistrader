import { beforeEach, describe, it, expect, vi } from 'vitest'
import { fireEvent, render, screen, within } from '@testing-library/react'
import { observable } from '@legendapp/state'
import { HoldingsTable } from '../HoldingsTable'
import { ContainerProvider } from '../../../container/ContainerContext'
import type { AppContainer } from '../../../container/types'
import { Decimal } from '../../../domain/shared/Decimal'
import type { AssetClassSubtotal, Holding, Lot } from '../../../domain/portfolio/types'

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

function renderTable(holdings: Holding[] = [SPY, QQQ], assetClasses: AssetClassSubtotal[] = [ETF_GROUP]) {
  const container = {
    indicatorStore: { indicators$: observable([]), loading$: observable(false) },
    routerStore: { navigate: vi.fn() },
  } as unknown as AppContainer
  return render(
    <ContainerProvider container={container}>
      <HoldingsTable
        holdings={holdings}
        assetClasses={assetClasses}
        currency="USD"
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
