import { beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, screen, within } from '@testing-library/react'
import { observable } from '@legendapp/state'
import { ContainerProvider } from '../../container/ContainerContext'
import type { AppContainer } from '../../container/types'
import { emptyConvictionStore } from '../../domain/conviction/testing/InMemoryConvictionRepository'
import { buildTickerIndicators } from '../../domain/radar/indicatorBuild'
import { Decimal } from '../../domain/shared/Decimal'
import type { Holding, AssetClassSubtotal } from '../../domain/portfolio/types'
import type { BasketMember, RankingRow } from '../../domain/basket/types'
import { marketsOf } from '../../domain/basket/market'
import type { Ticker } from '../../domain/ticker/types'
import { NO_DETAILS } from '../../domain/ticker/instrumentDetails'
import { BasketInfo, InstrumentInfo } from '../InstrumentInfo'
import { TickerSearchInput } from '../TickerSearchInput'
import { HoldingsTable } from '../../pages/Portfolio/HoldingsTable'
import { BasketMembersTable } from '../../pages/Baskets/BasketMembersTable'
import { FilteredBasketRankingTable } from '../../pages/Baskets/testing/FilteredBasketRankingTable'

function ticker(symbol: string, facts: Partial<Ticker> = {}): Ticker {
  return {
    symbol,
    name: null,
    currency: 'EUR',
    priceHint: 2,
    probability: null,
    trendMeanGrowth: null,
    trendStdDeviation: null,
    bias: null,
    horizon: null,
    beta: null,
    strategyId: null,
    instrumentType: 'stock',
    listingCountry: null,
    assetClassOverride: null,
    tradingViewCode: null,
    isin: null,
    description: null,
    ...facts,
  }
}

const SAN = ticker('SAN.MC', {
  name: 'Banco Santander',
  listingCountry: 'ES',
  isin: 'ES0113900J37',
  tradingViewCode: 'BME:SAN',
  description: 'Banco Santander provides retail and commercial banking products.',
})
const ITX = ticker('ITX.MC', { name: 'Inditex', listingCountry: 'ES', isin: 'ES0148396007', tradingViewCode: 'BME:ITX' })
const NEW = ticker('NEW', { name: 'Newly listed' }) // no facts yet

function containerWith(tickers: Ticker[]): AppContainer {
  return {
    indicatorStore: { indicators$: observable([]), loading$: observable(false) },
    routerStore: { navigate: vi.fn() },
    convictionStore: emptyConvictionStore(),
    vigorStore: { vigor$: observable({}), loading$: observable(false) },
    tickerStore: { tickers$: observable(tickers), searchTickers: async () => [] },
  } as unknown as AppContainer
}

const tooltip = () => screen.queryByRole('tooltip')

describe('InstrumentInfo popover', () => {
  beforeEach(() => {
    vi.useRealTimers()
  })

  const renderSan = () =>
    render(
      <div>
        <InstrumentInfo
          symbol="SAN.MC"
          name="Banco Santander"
          details={{
            description: SAN.description,
            market: 'ES',
            isin: SAN.isin,
            tradingViewCode: SAN.tradingViewCode,
          }}
        />
        <button type="button">elsewhere</button>
      </div>,
    )

  it('opens on hover and closes when the pointer leaves', () => {
    vi.useFakeTimers()
    renderSan()
    const icon = screen.getByRole('button', { name: 'About SAN.MC' })
    expect(tooltip()).toBeNull()

    fireEvent.mouseEnter(icon)
    expect(tooltip()).not.toBeNull()

    fireEvent.mouseLeave(icon)
    act(() => vi.advanceTimersByTime(500))
    expect(tooltip()).toBeNull()
  })

  it('shows the description, Market, ISIN and a TradingView link opening in a new tab', () => {
    renderSan()
    fireEvent.click(screen.getByRole('button', { name: 'About SAN.MC' }))
    const card = within(tooltip()!)

    expect(card.getByText(SAN.description!)).toBeTruthy()
    expect(card.getByText('Spain (ES)')).toBeTruthy()
    expect(card.getByText('ES0113900J37')).toBeTruthy()
    const link = card.getByRole('link', { name: /BME:SAN/ })
    expect(link.getAttribute('href')).toBe('https://www.tradingview.com/chart/?symbol=BME:SAN')
    expect(link.getAttribute('target')).toBe('_blank')
    expect(link.getAttribute('rel')).toContain('noopener')
  })

  it('stays open once clicked (tapped), until an outside click', () => {
    vi.useFakeTimers()
    renderSan()
    const icon = screen.getByRole('button', { name: 'About SAN.MC' })
    fireEvent.mouseEnter(icon)
    fireEvent.click(icon)
    fireEvent.mouseLeave(icon)
    act(() => vi.advanceTimersByTime(500))
    expect(tooltip()).not.toBeNull()

    fireEvent.mouseDown(screen.getByRole('button', { name: 'elsewhere' }))
    expect(tooltip()).toBeNull()
  })

  it('closes on Escape once pinned', () => {
    renderSan()
    fireEvent.click(screen.getByRole('button', { name: 'About SAN.MC' }))
    expect(tooltip()).not.toBeNull()

    fireEvent.keyDown(document, { key: 'Escape' })
    expect(tooltip()).toBeNull()
  })

  it('shows "—" for every fact the market does not give, and no link', () => {
    render(<InstrumentInfo symbol="NEW" name={null} details={NO_DETAILS} />)
    fireEvent.click(screen.getByRole('button', { name: 'About NEW' }))
    const card = within(tooltip()!)

    expect(card.getAllByText('—')).toHaveLength(4) // description, Market, ISIN, TradingView
    expect(card.queryByRole('link')).toBeNull()
  })

  it("tells a Basket's description and member count", () => {
    render(<BasketInfo name="Spanish banks" description="The IBEX's banks." memberCount={5} />)
    fireEvent.click(screen.getByRole('button', { name: 'About Spanish banks' }))
    const card = within(tooltip()!)

    expect(card.getByText("The IBEX's banks.")).toBeTruthy()
    expect(card.getByText('Members').nextElementSibling!.textContent).toBe('5')
  })
})

// ── In the tables ──

function holding(symbol: string, name: string): Holding {
  return {
    ticker: symbol,
    name,
    currency: 'EUR',
    units: Decimal.from(10),
    cost: Decimal.from(100),
    value: Decimal.from(120),
    weight: 0.5,
    unrealizedGain: Decimal.from(20),
    unrealizedGainPct: 0.2,
    lastPrice: Decimal.from(12),
    lastPriceDate: new Date('2026-12-17T00:00:00'),
    assetClass: 'domestic_stock',
    assetClassOverride: null,
    weightedDaysOpen: 100,
    xirr: null,
    lots: [],
    baskets: [],
  }
}

const GROUP: AssetClassSubtotal = {
  assetClass: 'domestic_stock',
  count: 3,
  invested: Decimal.from(300),
  portfolioValue: Decimal.from(360),
  unrealizedGain: Decimal.from(60),
  unrealizedGainPct: 0.2,
  weightedDaysOpen: 100,
  weight: 1,
  tickers: ['SAN.MC', 'ITX.MC', 'NEW'],
}

const search = (value: string) =>
  fireEvent.change(screen.getByRole('searchbox'), { target: { value } })

const firstCells = () =>
  screen
    .getAllByRole('row')
    .slice(1)
    .map((r) => r.querySelector('td')!.textContent ?? '')

describe('the ⓘ and the search in the tables', () => {
  beforeEach(() => localStorage.clear())

  it('Holdings: an ⓘ per Holding, and search by ISIN or TradingView Code', () => {
    render(
      <ContainerProvider container={containerWith([SAN, ITX, NEW])}>
        <HoldingsTable
          holdings={[holding('SAN.MC', 'Banco Santander'), holding('ITX.MC', 'Inditex'), holding('NEW', 'Newly listed')]}
          assetClasses={[GROUP]}
          currency="EUR"
          yearlyTarget={0.3}
          onOverride={async () => {}}
        />
      </ContainerProvider>,
    )
    fireEvent.click(screen.getByRole('button', { name: 'About SAN.MC' }))
    expect(within(tooltip()!).getByText('ES0113900J37')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'About NEW' })).toBeTruthy()

    search('es0148396007')
    expect(screen.queryByRole('button', { name: 'About SAN.MC' })).toBeNull()
    expect(screen.getByRole('button', { name: 'About ITX.MC' })).toBeTruthy()

    search('BME:SAN')
    expect(screen.getByRole('button', { name: 'About SAN.MC' })).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'About ITX.MC' })).toBeNull()
  })

  it('Basket members: an ⓘ per member, and search by ISIN or TradingView Code', () => {
    const members: BasketMember[] = [
      { symbol: 'SAN.MC', name: 'Banco Santander', heldIn: [] },
      { symbol: 'ITX.MC', name: 'Inditex', heldIn: [] },
      { symbol: 'NEW', name: 'Newly listed', heldIn: [] },
    ]
    render(
      <ContainerProvider container={containerWith([SAN, ITX, NEW])}>
        <BasketMembersTable yearlyTarget={0.3} members={members} onOpenPortfolio={() => {}} />
      </ContainerProvider>,
    )
    fireEvent.click(screen.getByRole('button', { name: 'About ITX.MC' }))
    expect(within(tooltip()!).getByRole('link', { name: /BME:ITX/ })).toBeTruthy()

    search('ES0113900J37')
    expect(firstCells()).toEqual(['SAN.MCBanco Santander'])
    search('bme:itx')
    expect(firstCells()).toEqual(['ITX.MCInditex'])
  })

  it('Baskets ranking: an ⓘ on Basket and Benchmark rows, and a Benchmark found by its code', () => {
    const rows: RankingRow[] = [
      {
        kind: 'curated',
        id: 1,
        name: 'Spanish banks',
        memberCount: 5,
        markets: marketsOf(['ES']),
        indicators: buildTickerIndicators('basket:1', [], null),
        description: "The IBEX's banks.",
        style: null,
      },
      {
        kind: 'benchmark',
        id: '^IBEX',
        name: 'IBEX 35',
        memberCount: null,
        markets: marketsOf(['ES']),
        indicators: buildTickerIndicators('^IBEX', [], null),
        details: { description: null, market: 'ES', isin: 'ES0SI0000005', tradingViewCode: 'BME:IBC' },
      },
    ]
    const onOpen = vi.fn()
    render(<FilteredBasketRankingTable rows={rows} onOpen={onOpen} />)

    fireEvent.click(screen.getByRole('button', { name: 'About Spanish banks' }))
    expect(within(tooltip()!).getByText("The IBEX's banks.")).toBeTruthy()
    // Neither the ⓘ nor its popover opens the Basket row they sit in.
    fireEvent.click(within(tooltip()!).getByText("The IBEX's banks."))
    expect(onOpen).not.toHaveBeenCalled()
    fireEvent.keyDown(document, { key: 'Escape' })

    fireEvent.click(screen.getByRole('button', { name: 'About ^IBEX' }))
    const card = within(tooltip()!)
    expect(card.getByText('Spain (ES)')).toBeTruthy()
    expect(card.getByRole('link', { name: /BME:IBC/ }).getAttribute('href')).toBe(
      'https://www.tradingview.com/chart/?symbol=BME:IBC',
    )

    search('BME:IBC')
    expect(firstCells()).toEqual(['IBEX 35'])
    search('es0si0000005')
    expect(firstCells()).toEqual(['IBEX 35'])
  })
})

describe('ticker search', () => {
  it('finds an existing ticker by ISIN or TradingView Code', () => {
    render(
      <ContainerProvider container={containerWith([SAN, ITX])}>
        <TickerSearchInput existingTickers={[SAN, ITX]} selectedTicker="" onTickerSelect={() => {}} />
      </ContainerProvider>,
    )
    const input = screen.getByPlaceholderText('Search ticker...')
    fireEvent.focus(input)

    fireEvent.change(input, { target: { value: 'ES0148396007' } })
    expect(screen.queryByText('SAN.MC')).toBeNull()
    expect(screen.getByText('ITX.MC')).toBeTruthy()

    fireEvent.change(input, { target: { value: 'bme:san' } })
    expect(screen.getByText('SAN.MC')).toBeTruthy()
    expect(screen.queryByText('ITX.MC')).toBeNull()
  })
})
