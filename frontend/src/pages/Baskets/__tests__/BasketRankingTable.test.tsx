import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, within } from '@testing-library/react'
import { buildTickerIndicators } from '../../../domain/radar/indicatorBuild'
import { marketsOf } from '../../../domain/basket/market'
import type { RankingRow } from '../../../domain/basket/types'
import { FilteredBasketRankingTable } from '../testing/FilteredBasketRankingTable'

const basket = (id: number, name: string, members: (string | null)[]): RankingRow => ({
  kind: 'curated',
  id,
  name,
  memberCount: members.length,
  markets: marketsOf(members),
  indicators: buildTickerIndicators(`B${id}`, [], null),
  description: null,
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
