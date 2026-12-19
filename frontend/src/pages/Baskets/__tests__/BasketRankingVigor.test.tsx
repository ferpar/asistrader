import { beforeEach, describe, expect, it } from 'vitest'
import { fireEvent, render, screen, within } from '@testing-library/react'
import { FilteredBasketRankingTable } from '../testing/FilteredBasketRankingTable'
import { buildTickerIndicators } from '../../../domain/radar/indicatorBuild'
import type { RankingRow } from '../../../domain/basket/types'
import { vigorOf } from '../../../domain/vigor/testing/fixtures'
import { NO_DETAILS } from '../../../domain/ticker/instrumentDetails'

const markets = { known: [], unknown: 0 }
const ind = (key: string) => buildTickerIndicators(key, [], null)

const ROWS: RankingRow[] = [
  { kind: 'curated', id: 1, name: 'Chips', memberCount: 3, markets, indicators: ind('b1'), description: null, style: null, vigor: vigorOf(72) },
  { kind: 'personal', id: 2, name: 'Mine', memberCount: 1, markets, indicators: ind('b2'), description: null, style: null, vigor: vigorOf(25) },
  { kind: 'curated', id: 3, name: 'New', memberCount: 0, markets, indicators: ind('b3'), description: null, style: null },
  { kind: 'benchmark', id: '^GSPC', name: 'S&P 500', memberCount: null, markets, indicators: ind('^GSPC'), details: NO_DETAILS, vigor: vigorOf(48) },
]

const names = () =>
  within(screen.getAllByRole('rowgroup')[1])
    .getAllByRole('row')
    .map((r) => r.querySelector('td')!.textContent)

/** The text of the Vigor cell in the row named `name`. */
function vigorCell(name: string): string {
  const headers = Array.from(document.querySelectorAll('thead th'))
  const column = headers.findIndex((th) => th.textContent?.startsWith('Vigor'))
  const row = within(screen.getAllByRole('rowgroup')[1])
    .getAllByRole('row')
    .find((r) => r.querySelector('td')!.textContent === name)!
  return row.querySelectorAll('td')[column].textContent ?? ''
}

describe('Vigor on the Basket ranking', () => {
  beforeEach(() => localStorage.clear())

  it('shows every Basket and benchmark row its Vigor, — when not scored', () => {
    render(<FilteredBasketRankingTable rows={ROWS} onOpen={() => {}} />)
    expect(vigorCell('Chips')).toBe('72')
    expect(vigorCell('Mine')).toBe('25')
    expect(vigorCell('S&P 500')).toBe('48')
    expect(vigorCell('New')).toBe('—')
  })

  it('shows a benchmark row its breakdown on hover', () => {
    render(<FilteredBasketRankingTable rows={ROWS} onOpen={() => {}} />)
    fireEvent.mouseEnter(screen.getByLabelText('Vigor 48 of 100'))
    expect(within(screen.getByRole('tooltip')).getByText('Trend rates')).toBeTruthy()
  })

  it('sorts Baskets and benchmarks together by Vigor, unscored last', () => {
    render(<FilteredBasketRankingTable rows={ROWS} onOpen={() => {}} />)
    const header = screen.getByRole('columnheader', { name: /^Vigor/ })
    fireEvent.click(header)
    expect(names()).toEqual(['Mine', 'S&P 500', 'Chips', 'New'])
    fireEvent.click(header)
    expect(names()).toEqual(['Chips', 'S&P 500', 'Mine', 'New'])
  })

  it('filters on Vigor', () => {
    render(<FilteredBasketRankingTable rows={ROWS} onOpen={() => {}} />)
    const bar = screen.getByRole('group', { name: 'Filters' })
    fireEvent.click(within(bar).getByRole('button', { name: '+ Filter' }))
    const editor = screen.getByRole('form', { name: 'Edit filter' })
    fireEvent.change(within(editor).getByLabelText('Filter column'), {
      target: { value: within(editor).getByRole('option', { name: 'Vigor' }).getAttribute('value') },
    })
    fireEvent.change(within(editor).getByLabelText('Comparison'), { target: { value: '>' } })
    fireEvent.change(within(editor).getByLabelText(/^Threshold/), { target: { value: '40' } })
    fireEvent.click(within(editor).getByRole('button', { name: 'Apply' }))
    expect(names().sort()).toEqual(['Chips', 'S&P 500'])
  })
})
