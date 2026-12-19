import { beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, screen, within } from '@testing-library/react'
import { observable } from '@legendapp/state'
import { ContainerProvider } from '../../../container/ContainerContext'
import type { AppContainer } from '../../../container/types'
import { ConvictionStore } from '../../../domain/conviction/ConvictionStore'
import { InMemoryConvictionRepository } from '../../../domain/conviction/testing/InMemoryConvictionRepository'
import type { BasketMember } from '../../../domain/basket/types'
import type { AssetClassSubtotal, Holding } from '../../../domain/portfolio/types'
import { Decimal } from '../../../domain/shared/Decimal'
import { HoldingsTable } from '../../../pages/Portfolio/HoldingsTable'
import { BasketMembersTable } from '../../../pages/Baskets/BasketMembersTable'

function holding(ticker: string): Holding {
  return {
    ticker,
    name: null,
    currency: 'USD',
    units: Decimal.from(1),
    cost: Decimal.from(100),
    value: Decimal.from(100),
    weight: null,
    unrealizedGain: Decimal.from(0),
    unrealizedGainPct: null,
    lastPrice: Decimal.from(100),
    lastPriceDate: new Date('2026-12-01T00:00:00'),
    assetClass: 'etf',
    assetClassOverride: null,
    weightedDaysOpen: 10,
    xirr: null,
    lots: [],
    baskets: [],
  }
}

const HOLDINGS = ['SPY', 'QQQ', 'IWM'].map(holding)
const GROUP: AssetClassSubtotal = {
  assetClass: 'etf',
  count: 3,
  invested: Decimal.from(300),
  portfolioValue: Decimal.from(300),
  unrealizedGain: Decimal.from(0),
  unrealizedGainPct: null,
  weightedDaysOpen: 10,
  weight: 1,
  tickers: ['SPY', 'QQQ', 'IWM'],
}
const MEMBERS: BasketMember[] = ['SPY', 'QQQ', 'IWM'].map((symbol) => ({ symbol, name: null, heldIn: [] }))

async function setup() {
  const repo = new InMemoryConvictionRepository()
  const convictionStore = new ConvictionStore(repo)
  await convictionStore.scopeToUser(1)
  const container = {
    indicatorStore: { indicators$: observable([]), loading$: observable(false) },
    routerStore: { navigate: vi.fn() },
    convictionStore,
    vigorStore: { vigor$: observable({}), loading$: observable(false) },
    tickerStore: { tickers$: observable([]) },
  } as unknown as AppContainer
  const renderBoth = () =>
    render(
      <ContainerProvider container={container}>
        <section aria-label="Holdings">
          <HoldingsTable holdings={HOLDINGS} assetClasses={[GROUP]} currency="USD" yearlyTarget={0.3} onOverride={vi.fn(async () => {})} />
        </section>
        <section aria-label="Members">
          <BasketMembersTable yearlyTarget={0.3} members={MEMBERS} onOpenPortfolio={() => {}} />
        </section>
      </ContainerProvider>,
    )
  return { repo, convictionStore, renderBoth }
}

const holdings = () => screen.getByRole('region', { name: 'Holdings' })
const members = () => screen.getByRole('region', { name: 'Members' })
const select = (table: HTMLElement, symbol: string) =>
  within(table).getByLabelText(`Conviction of ${symbol}`) as HTMLSelectElement

async function choose(table: HTMLElement, symbol: string, value: string) {
  await act(async () => {
    fireEvent.change(select(table, symbol), { target: { value } })
  })
}

describe('Conviction column', () => {
  beforeEach(() => localStorage.clear())

  it('offers −2…+2 or none, none by default', async () => {
    const { renderBoth } = await setup()
    renderBoth()
    const options = Array.from(select(holdings(), 'SPY').options).map((o) => o.textContent)
    expect(options).toEqual(['—', '−2', '−1', '0', '+1', '+2'])
    expect(select(holdings(), 'SPY').value).toBe('')
    expect(select(members(), 'SPY').value).toBe('')
  })

  it('sets, changes and clears from either table, showing in the other', async () => {
    const { renderBoth, repo } = await setup()
    renderBoth()

    await choose(holdings(), 'SPY', '1')
    expect(select(members(), 'SPY').value).toBe('1')

    repo.now = new Date('2026-12-19T12:00:00')
    await choose(members(), 'SPY', '-2')
    expect(select(holdings(), 'SPY').value).toBe('-2')

    repo.now = new Date('2026-12-20T12:00:00')
    await choose(holdings(), 'SPY', '')
    expect(select(members(), 'SPY').value).toBe('')
    // Every change is kept.
    expect((await repo.fetchConvictions())[0].history.map((e) => e.value)).toEqual([null, -2, 1])
  })

  it('colours the value red to green', async () => {
    const { renderBoth } = await setup()
    renderBoth()
    await choose(holdings(), 'SPY', '2')
    await choose(holdings(), 'QQQ', '-1')
    expect(select(holdings(), 'SPY').className).toContain('strongPositive')
    expect(select(holdings(), 'QQQ').className).toContain('negative')
    expect(select(holdings(), 'IWM').className).toContain('none')
  })

  it('shows the dated history newest first on hover', async () => {
    const { renderBoth, repo } = await setup()
    renderBoth()
    expect(select(holdings(), 'SPY').title).toBe('No Conviction set')

    repo.now = new Date('2026-11-12T12:00:00')
    await choose(holdings(), 'SPY', '-1')
    repo.now = new Date('2026-12-03T12:00:00')
    await choose(members(), 'SPY', '1')

    const expected = '+1 since 3 Dec · was −1 from 12 Nov'
    expect(select(holdings(), 'SPY').title).toBe(expected)
    expect(select(members(), 'SPY').title).toBe(expected)
  })

  it('keeps the value and says why when saving fails', async () => {
    const { renderBoth, repo } = await setup()
    renderBoth()
    await choose(holdings(), 'SPY', '1')
    repo.failNext = 'Server down'
    await choose(holdings(), 'SPY', '2')
    expect(select(holdings(), 'SPY').value).toBe('1')
    expect(select(holdings(), 'SPY').title).toMatch(/^Not saved: Server down/)
  })

  it('sorts by Conviction, none last', async () => {
    const { renderBoth } = await setup()
    renderBoth()
    await choose(members(), 'QQQ', '2')
    await choose(members(), 'IWM', '-1')

    const header = within(members()).getByRole('columnheader', { name: /^Conviction/ })
    /** Member symbols top to bottom (each row's first cell starts with it). */
    const order = () =>
      Array.from(members().querySelectorAll('tbody tr')).map((tr) => tr.querySelector('td span')?.textContent)
    // Momentum is the default sort; click Conviction alone.
    fireEvent.click(header)
    const first = order()
    fireEvent.click(header)
    const second = order()
    const descending = first[0] === 'QQQ' ? first : second
    const ascending = first[0] === 'QQQ' ? second : first
    expect(descending).toEqual(['QQQ', 'IWM', 'SPY'])
    expect(ascending).toEqual(['IWM', 'QQQ', 'SPY'])
  })

  it('filters on a Conviction threshold', async () => {
    const { renderBoth } = await setup()
    renderBoth()
    await choose(holdings(), 'QQQ', '2')
    await choose(holdings(), 'IWM', '-1')

    const bar = within(holdings()).getByRole('group', { name: 'Filters' })
    fireEvent.click(within(bar).getByRole('button', { name: '+ Filter' }))
    const editor = screen.getByRole('form', { name: 'Edit filter' })
    fireEvent.change(within(editor).getByLabelText('Filter column'), {
      target: { value: within(editor).getByRole('option', { name: 'Conviction' }).getAttribute('value') },
    })
    fireEvent.change(within(editor).getByLabelText('Comparison'), { target: { value: '>' } })
    fireEvent.change(within(editor).getByLabelText(/^Threshold/), { target: { value: '0' } })
    fireEvent.click(within(editor).getByRole('button', { name: 'Apply' }))

    const shown = Array.from(holdings().querySelectorAll('tbody tr strong')).map((el) => el.textContent)
    expect(shown).toEqual(['QQQ'])
    expect(within(bar).getByRole('button', { name: 'Remove filter Conviction > 0' })).toBeTruthy()
  })

  it('never shows another user\'s Conviction', async () => {
    const { renderBoth, repo, convictionStore } = await setup()
    renderBoth()
    await choose(holdings(), 'SPY', '2')

    repo.userId = 2
    await act(async () => {
      await convictionStore.scopeToUser(2)
    })
    expect(select(holdings(), 'SPY').value).toBe('')
    expect(select(members(), 'SPY').value).toBe('')
    expect(select(holdings(), 'SPY').title).toBe('No Conviction set')
  })
})
