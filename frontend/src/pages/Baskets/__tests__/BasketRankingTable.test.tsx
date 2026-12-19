import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, within } from '@testing-library/react'
import { buildTickerIndicators } from '../../../domain/radar/indicatorBuild'
import { marketsOf } from '../../../domain/basket/market'
import type { BasketStyle, RankingRow } from '../../../domain/basket/types'
import { FilteredBasketRankingTable } from '../testing/FilteredBasketRankingTable'

const basket = (
  id: number,
  name: string,
  members: (string | null)[],
  style: BasketStyle | null = null,
): RankingRow => ({
  kind: 'curated',
  id,
  name,
  memberCount: members.length,
  markets: marketsOf(members),
  indicators: buildTickerIndicators(`B${id}`, [], null),
  description: null,
  style,
})

const benchmark = (symbol: string, name: string, market: string | null): RankingRow => ({
  kind: 'benchmark',
  id: symbol,
  name,
  memberCount: null,
  markets: marketsOf([market]),
  indicators: buildTickerIndicators(symbol, [], null),
  details: { description: null, market, isin: null, tradingViewCode: null },
})

const ROWS: RankingRow[] = [
  basket(1, 'Spanish banks', ['ES', 'ES']),
  basket(2, 'Europe', ['DE', 'FR', 'DE', null]),
  basket(3, 'World', ['US', 'DE', 'FR', 'ES']),
  basket(4, 'Fresh', [null]),
  benchmark('^GSPC', 'S&P 500', 'US'),
]

const rowOf = (name: string) => screen.getByText(name).closest('tr')!
const marketCell = (name: string) => {
  const headers = screen.getAllByRole('columnheader').map((th) => th.textContent)
  return within(rowOf(name)).getAllByRole('cell')[headers.findIndex((h) => h?.startsWith('Market'))]
}
const bodyNames = () =>
  within(screen.getAllByRole('rowgroup')[1])
    .getAllByRole('row')
    .map((r) => r.querySelector('td')!.textContent)

describe('Market column on the Basket ranking', () => {
  beforeEach(() => localStorage.clear())

  it('shows one flag with the code, up to 3 flags, or Mixed with the full list on hover', () => {
    render(<FilteredBasketRankingTable rows={ROWS} onOpen={() => {}} />)

    expect(marketCell('Spanish banks').textContent).toBe('🇪🇸 ES')
    expect(marketCell('Europe').textContent).toBe('🇩🇪🇫🇷')
    expect(marketCell('World').textContent).toBe('Mixed')
    expect(marketCell('World').querySelector('[title]')!.getAttribute('title')).toBe(
      'Germany (DE) ×1, Spain (ES) ×1, France (FR) ×1, United States (US) ×1',
    )
    expect(marketCell('Europe').querySelector('[title]')!.getAttribute('title')).toBe(
      'Germany (DE) ×2, France (FR) ×1; 1 member with unknown Market',
    )
    expect(marketCell('Fresh').textContent).toBe('—')
    expect(marketCell('S&P 500').textContent).toBe('🇺🇸 US')
  })

  it('sorts by Market', () => {
    render(<FilteredBasketRankingTable rows={ROWS} onOpen={() => {}} />)

    fireEvent.click(screen.getByRole('columnheader', { name: /^Market/ }))
    const ascending = bodyNames()
    // By the column's text ("DE, FR", "ES", "Mixed", "US"); no Market sorts last.
    expect(ascending).toEqual(['Europe', 'Spanish banks', 'World', 'S&P 500', 'Fresh'])
  })

  it('finds rows by Market in the search, by code or country name', () => {
    render(<FilteredBasketRankingTable rows={ROWS} onOpen={() => {}} />)
    const search = screen.getByRole('searchbox')

    fireEvent.change(search, { target: { value: 'spain' } })
    expect(bodyNames()).toEqual(['Spanish banks', 'World'])

    fireEvent.change(search, { target: { value: 'united states' } })
    expect(bodyNames()).toEqual(['World', 'S&P 500'])
  })
})

describe('Opening a Basket from the ranking', () => {
  beforeEach(() => localStorage.clear())

  it('opens a Basket from anywhere on its row, once', () => {
    const onOpen = vi.fn()
    render(<FilteredBasketRankingTable rows={ROWS} onOpen={onOpen} />)

    fireEvent.click(marketCell('Europe'))
    expect(onOpen).toHaveBeenCalledWith(2)

    onOpen.mockClear()
    fireEvent.click(screen.getByRole('button', { name: 'Spanish banks' }))
    expect(onOpen).toHaveBeenCalledTimes(1)
    expect(onOpen).toHaveBeenCalledWith(1)
  })

  it('marks Basket rows with a trailing chevron, and leaves benchmark rows inert', () => {
    const onOpen = vi.fn()
    render(<FilteredBasketRankingTable rows={ROWS} onOpen={onOpen} />)

    expect(rowOf('Europe').textContent).toContain('›')
    expect(rowOf('S&P 500').textContent).not.toContain('›')
    // Its only button is the ⓘ, which tells what it is rather than opening anything.
    expect(within(rowOf('S&P 500')).getAllByRole('button').map((b) => b.getAttribute('aria-label'))).toEqual([
      'About ^GSPC',
    ])

    fireEvent.click(rowOf('S&P 500'))
    fireEvent.click(screen.getByText('S&P 500'))
    expect(onOpen).not.toHaveBeenCalled()
  })

  it('keeps the name a button for keyboard users', () => {
    render(<FilteredBasketRankingTable rows={ROWS} onOpen={() => {}} />)

    const name = screen.getByRole('button', { name: 'Europe' })
    name.focus()
    expect(document.activeElement).toBe(name)
  })

  it("doesn't open the Basket when one of its actions is used", () => {
    const onOpen = vi.fn()
    const onCopy = vi.fn()
    render(
      <FilteredBasketRankingTable
        rows={ROWS}
        onOpen={onOpen}
        renderActions={(row) => (
          <button type="button" onClick={() => onCopy(row.id)}>
            Copy
          </button>
        )}
      />,
    )

    fireEvent.click(within(rowOf('Europe')).getByRole('button', { name: 'Copy' }))
    expect(onCopy).toHaveBeenCalledWith(2)
    expect(onOpen).not.toHaveBeenCalled()
  })
})

const GROWTH: BasketStyle = {
  key: 'growth',
  name: 'Growth',
  driver: 'Future earnings growth',
  sensitivities: ['Capex', 'Innovation', 'Interest rates', 'Liquidity'],
}
const FINANCIAL: BasketStyle = {
  key: 'financial',
  name: 'Financial',
  driver: 'Profitability of financial intermediation',
  sensitivities: ['Rates', 'Yield curve', 'Credit', 'Defaults'],
}

describe('Style column on the Basket ranking', () => {
  beforeEach(() => localStorage.clear())

  const STYLED: RankingRow[] = [
    basket(1, 'Spanish banks', ['ES'], FINANCIAL),
    basket(2, 'AI', ['US'], GROWTH),
    basket(3, 'Chips', ['US'], GROWTH),
    basket(4, 'Spain', ['ES']),
    benchmark('^GSPC', 'S&P 500', 'US'),
  ]
  const cellUnder = (name: string, column: string) => {
    const headers = screen.getAllByRole('columnheader').map((th) => th.textContent)
    return within(rowOf(name)).getAllByRole('cell')[headers.findIndex((h) => h?.startsWith(column))]
  }
  const filterBar = () => screen.getByRole('group', { name: 'Filters' })
  function pickStyles(labels: string[]) {
    fireEvent.click(within(filterBar()).getByRole('button', { name: '+ Filter' }))
    const editor = screen.getByRole('form', { name: 'Edit filter' })
    fireEvent.change(within(editor).getByLabelText('Filter column'), { target: { value: 'style' } })
    for (const label of labels) fireEvent.click(within(editor).getByRole('checkbox', { name: label }))
    fireEvent.click(within(editor).getByRole('button', { name: 'Apply' }))
  }

  it('shows the Style next to Kind, with its driver and sensitivities on hover; — without one', () => {
    render(<FilteredBasketRankingTable rows={STYLED} onOpen={() => {}} />)

    const headers = screen.getAllByRole('columnheader').map((th) => th.textContent)
    expect(headers.findIndex((h) => h?.startsWith('Style'))).toBe(headers.findIndex((h) => h?.startsWith('Kind')) + 1)
    expect(cellUnder('AI', 'Style').textContent).toBe('Growth')
    expect(screen.getAllByTitle(/^Driver: Future earnings growth/)[0].getAttribute('title')).toBe(
      'Driver: Future earnings growth\nSensitivities: Capex, Innovation, Interest rates, Liquidity',
    )
    expect(within(cellUnder('Spanish banks', 'Style')).getByText('Financial').getAttribute('title')).toBe(
      'Driver: Profitability of financial intermediation\nSensitivities: Rates, Yield curve, Credit, Defaults',
    )
    expect(cellUnder('Spain', 'Style').textContent).toBe('—')
    expect(cellUnder('S&P 500', 'Style').textContent).toBe('—')
  })

  it('sorts by Style, no Style last', () => {
    render(<FilteredBasketRankingTable rows={STYLED} onOpen={() => {}} />)

    fireEvent.click(screen.getByRole('columnheader', { name: /^Style/ }))
    const names = bodyNames()
    expect(names.slice(0, 3)).toEqual(['Spanish banks', 'AI', 'Chips'])
    expect(names.slice(3).sort()).toEqual(['S&P 500', 'Spain'])
  })

  it('offers each Style present and "No Style" in the "is one of" filter', () => {
    render(<FilteredBasketRankingTable rows={STYLED} onOpen={() => {}} />)

    fireEvent.click(within(filterBar()).getByRole('button', { name: '+ Filter' }))
    const editor = screen.getByRole('form', { name: 'Edit filter' })
    fireEvent.change(within(editor).getByLabelText('Filter column'), { target: { value: 'style' } })
    expect(within(editor).getAllByRole('checkbox').map((c) => c.parentElement!.textContent)).toEqual([
      'Financial',
      'Growth',
      'No Style',
    ])
  })

  it('filters by Style', () => {
    render(<FilteredBasketRankingTable rows={STYLED} onOpen={() => {}} />)

    pickStyles(['Growth'])

    expect(screen.getByRole('button', { name: 'Edit filter Style: Growth' })).toBeTruthy()
    expect(bodyNames().sort()).toEqual(['AI', 'Chips'])
  })

  it('keeps the rows without a Style, Benchmarks included, under "No Style"', () => {
    render(<FilteredBasketRankingTable rows={STYLED} onOpen={() => {}} />)

    pickStyles(['No Style', 'Financial'])

    expect(screen.getByRole('button', { name: 'Edit filter Style: Financial, No Style' })).toBeTruthy()
    expect(bodyNames().sort()).toEqual(['S&P 500', 'Spain', 'Spanish banks'])
  })
})
