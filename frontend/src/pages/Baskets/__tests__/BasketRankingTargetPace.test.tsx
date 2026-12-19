import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, within } from '@testing-library/react'
import { buildIndexIndicators } from '../../../domain/radar/indicatorBuild'
import { marketsOf } from '../../../domain/basket/market'
import type { RankingRow } from '../../../domain/basket/types'
import type { DatedClose } from '../../../domain/radar/types'
import { CALENDAR_AS_OF, calendarCloses } from '../../../domain/targetPace/testing/fixtures'
import { FilteredBasketRankingTable } from '../testing/FilteredBasketRankingTable'

const points = (closes: DatedClose[]) => closes.map((c) => ({ date: c.date, value: c.close }))

const basket = (id: number, name: string, closes: DatedClose[]): RankingRow => ({
  kind: 'curated',
  id,
  name,
  memberCount: 2,
  markets: marketsOf(['US']),
  indicators: buildIndexIndicators(`basket:${id}`, points(closes), null),
  description: null,
  style: null,
})

const benchmark = (symbol: string, name: string, closes: DatedClose[]): RankingRow => ({
  kind: 'benchmark',
  id: symbol,
  name,
  memberCount: null,
  markets: marketsOf(['US']),
  indicators: buildIndexIndicators(symbol, points(closes), null),
  details: { description: null, market: 'US', isin: null, tradingViewCode: null },
})

const ROWS: RankingRow[] = [
  basket(1, 'Quick', calendarCloses(0.145)), // ahead 6d
  basket(2, 'Slow', calendarCloses(0.1)), // behind 87d
  basket(3, 'Falling', calendarCloses(-0.05)), // receding
  basket(4, 'Empty', []), // no index yet
  benchmark('^GSPC', 'S&P 500', calendarCloses(0.15)), // reached
  benchmark('^NEW', 'Listed in May', calendarCloses(0.1, '2026-05-31')), // behind 87d, from its own first close
]

const rowOf = (name: string) => screen.getByText(name).closest('tr') as HTMLElement
const paceCell = (name: string) => {
  const headers = screen.getAllByRole('columnheader').map((th) => th.textContent)
  return within(rowOf(name)).getAllByRole('cell')[headers.findIndex((h) => h?.startsWith('Target Pace'))]
}
const bodyNames = () =>
  within(screen.getAllByRole('rowgroup')[1])
    .getAllByRole('row')
    .map((r) => r.querySelector('td')!.textContent)

describe('Target Pace on the Basket ranking', () => {
  beforeEach(() => {
    localStorage.clear()
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(CALENDAR_AS_OF)
  })
  afterEach(() => {
    vi.useRealTimers()
  })

  it('measures Baskets on their Basket Index and Benchmarks on the calendar year', () => {
    render(<FilteredBasketRankingTable rows={ROWS} onOpen={() => {}} />)

    expect(paceCell('Quick').textContent).toBe('ahead 6d')
    expect(paceCell('Slow').textContent).toBe('behind 87d')
    expect(paceCell('Falling').textContent).toBe('receding')
    expect(paceCell('S&P 500').textContent).toBe('reached')
    expect(paceCell('Empty').textContent).toBe('—')
    expect(paceCell('Empty').getAttribute('title')).toBe('No price data available')

    expect(paceCell('Slow').getAttribute('title')).toContain(
      'Target 130 by 2026-12-31: +30.0% on the year’s first close 100 (2026-01-01)',
    )
    // A series that starts mid-year runs from its own first close.
    expect(paceCell('Listed in May').textContent).toBe('behind 87d')
    expect(paceCell('Listed in May').getAttribute('title')).toContain('year’s first close 100 (2026-05-31)')
  })

  it("follows the user's Yearly Target", () => {
    // 1.5 × 100 = 150: the S&P 500 (130.15, +0.15 a day) is 132 days away, 120 behind.
    render(<FilteredBasketRankingTable rows={ROWS} onOpen={() => {}} yearlyTarget={0.5} />)
    expect(paceCell('S&P 500').textContent).toBe('behind 120d')
  })

  it('sorts by days ahead, reached on top and receding at the bottom, unmeasured last', () => {
    render(<FilteredBasketRankingTable rows={ROWS} onOpen={() => {}} />)
    const header = screen.getByRole('columnheader', { name: /^Target Pace/ })

    fireEvent.click(header)
    expect(bodyNames()).toEqual(['Falling', 'Slow', 'Listed in May', 'Quick', 'S&P 500', 'Empty'])
    fireEvent.click(header)
    expect(bodyNames()).toEqual(['S&P 500', 'Quick', 'Slow', 'Listed in May', 'Falling', 'Empty'])
  })

  it('filters "is one of" on the state', () => {
    render(<FilteredBasketRankingTable rows={ROWS} onOpen={() => {}} />)
    fireEvent.click(within(screen.getByRole('group', { name: 'Filters' })).getByRole('button', { name: '+ Filter' }))
    const editor = screen.getByRole('form', { name: 'Edit filter' })
    fireEvent.change(within(editor).getByLabelText('Filter column'), {
      target: { value: within(editor).getByRole('option', { name: 'Target Pace' }).getAttribute('value') },
    })
    for (const state of ['Behind', 'Reached']) {
      fireEvent.click(within(editor).getByRole('checkbox', { name: new RegExp(state) }))
    }
    fireEvent.click(within(editor).getByRole('button', { name: 'Apply' }))

    expect(screen.getByRole('button', { name: 'Edit filter Target Pace: Behind, Reached' })).toBeTruthy()
    expect(bodyNames().sort()).toEqual(['Listed in May', 'S&P 500', 'Slow'])
  })
})
