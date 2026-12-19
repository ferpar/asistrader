import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, within } from '@testing-library/react'
import { observable } from '@legendapp/state'
import { ContainerProvider } from '../../../container/ContainerContext'
import type { AppContainer } from '../../../container/types'
import { emptyConvictionStore } from '../../../domain/conviction/testing/InMemoryConvictionRepository'
import { buildTickerIndicators } from '../../../domain/radar/indicatorBuild'
import type { BasketMember } from '../../../domain/basket/types'
import { CALENDAR_AS_OF, calendarCloses } from '../../../domain/targetPace/testing/fixtures'
import { BasketMembersTable } from '../BasketMembersTable'

const MEMBERS: BasketMember[] = ['AAA', 'BBB', 'CCC', 'DDD', 'EEE', 'FFF'].map((symbol) => ({
  symbol,
  name: null,
  heldIn: [],
}))

const INDICATORS = [
  buildTickerIndicators('AAA', calendarCloses(0.145), null), // ahead 6d
  buildTickerIndicators('BBB', calendarCloses(0.1), null), // behind 87d
  buildTickerIndicators('CCC', calendarCloses(-0.05), null), // receding
  buildTickerIndicators('DDD', calendarCloses(0.15), null), // reached
  buildTickerIndicators('EEE', calendarCloses(0.1, '2026-11-01'), null), // listed in November: too short
  // FFF not measured
]

function renderMembers(yearlyTarget = 0.3) {
  const container = {
    indicatorStore: { indicators$: observable(INDICATORS), loading$: observable(false) },
    convictionStore: emptyConvictionStore(),
    vigorStore: { vigor$: observable({}), loading$: observable(false) },
    tickerStore: { tickers$: observable([]) },
  } as unknown as AppContainer
  return render(
    <ContainerProvider container={container}>
      <BasketMembersTable members={MEMBERS} yearlyTarget={yearlyTarget} onOpenPortfolio={() => {}} />
    </ContainerProvider>,
  )
}

const rowOf = (symbol: string) => screen.getByText(symbol).closest('tr') as HTMLElement
const paceCell = (symbol: string) => {
  const headers = screen.getAllByRole('columnheader').map((th) => th.textContent)
  return within(rowOf(symbol)).getAllByRole('cell')[headers.findIndex((h) => h?.startsWith('Target Pace'))]
}
const order = () =>
  within(screen.getAllByRole('rowgroup')[1])
    .getAllByRole('row')
    .map((r) => r.querySelector('td strong, td span')!.textContent)

describe('Target Pace on the Basket members', () => {
  beforeEach(() => {
    localStorage.clear()
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(CALENDAR_AS_OF)
  })
  afterEach(() => {
    vi.useRealTimers()
  })

  it('measures each member on the calendar year against the Yearly Target', () => {
    renderMembers()

    expect(paceCell('AAA').textContent).toBe('ahead 6d')
    expect(paceCell('BBB').textContent).toBe('behind 87d')
    expect(paceCell('CCC').textContent).toBe('receding')
    expect(paceCell('DDD').textContent).toBe('reached')
    expect(paceCell('BBB').getAttribute('title')).toContain(
      'Target 130 by 2026-12-31: +30.0% on the year’s first close 100 (2026-01-01)',
    )
    expect(paceCell('EEE').textContent).toBe('—')
    expect(paceCell('EEE').getAttribute('title')).toMatch(/Not enough price history/)
    expect(paceCell('FFF').textContent).toBe('—')
  })

  it("follows the user's Yearly Target", () => {
    renderMembers(0.5)
    // 150 is 132 days away for DDD (130.15, +0.15 a day): 120 behind.
    expect(paceCell('DDD').textContent).toBe('behind 120d')
  })

  it('sorts by days ahead, reached on top and receding at the bottom, unmeasured last', () => {
    renderMembers()
    const header = screen.getByRole('columnheader', { name: /^Target Pace/ })

    fireEvent.click(header)
    expect(order()).toEqual(['CCC', 'BBB', 'AAA', 'DDD', 'EEE', 'FFF'])
    fireEvent.click(header)
    expect(order()).toEqual(['DDD', 'AAA', 'BBB', 'CCC', 'EEE', 'FFF'])
  })

  it('filters "is one of" on the state', () => {
    renderMembers()
    fireEvent.click(within(screen.getByRole('group', { name: 'Filters' })).getByRole('button', { name: '+ Filter' }))
    const editor = screen.getByRole('form', { name: 'Edit filter' })
    fireEvent.change(within(editor).getByLabelText('Filter column'), {
      target: { value: within(editor).getByRole('option', { name: 'Target Pace' }).getAttribute('value') },
    })
    for (const state of ['Ahead', 'Receding']) {
      fireEvent.click(within(editor).getByRole('checkbox', { name: new RegExp(state) }))
    }
    fireEvent.click(within(editor).getByRole('button', { name: 'Apply' }))

    expect(screen.getByRole('button', { name: 'Edit filter Target Pace: Ahead, Receding' })).toBeTruthy()
    expect(order().sort()).toEqual(['AAA', 'CCC'])
  })
})
