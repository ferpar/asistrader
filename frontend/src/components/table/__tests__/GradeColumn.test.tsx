import { beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, screen, within } from '@testing-library/react'
import { observable } from '@legendapp/state'
import { observer } from '@legendapp/state/react'
import { ContainerProvider } from '../../../container/ContainerContext'
import type { AppContainer } from '../../../container/types'
import { ConvictionStore } from '../../../domain/conviction/ConvictionStore'
import { InMemoryConvictionRepository } from '../../../domain/conviction/testing/InMemoryConvictionRepository'
import type { ConvictionValue } from '../../../domain/conviction/types'
import { InMemoryVigorThresholdRepository } from '../../../domain/grade/testing/InMemoryVigorThresholdRepository'
import { VigorThresholdStore } from '../../../domain/grade/VigorThresholdStore'
import type { BasketMember } from '../../../domain/basket/types'
import type { AssetClassSubtotal, Holding, Lot } from '../../../domain/portfolio/types'
import { buildTickerIndicators } from '../../../domain/radar/indicatorBuild'
import { Decimal } from '../../../domain/shared/Decimal'
import { calendarCloses } from '../../../domain/targetPace/testing/fixtures'
import { vigorOf } from '../../../domain/vigor/testing/fixtures'
import { BasketMembersTable } from '../../../pages/Baskets/BasketMembersTable'
import { HoldingsTable } from '../../../pages/Portfolio/HoldingsTable'
import { useGradeSetting } from '../useGradeSetting'

function lot(date: string): Lot {
  return {
    date: new Date(`${date}T00:00:00`),
    units: Decimal.from(1),
    buyPrice: Decimal.from(50),
    cost: Decimal.from(50),
    value: Decimal.from(50),
    unrealizedGain: Decimal.from(0),
    unrealizedGainPct: 0,
    daysOpen: 10,
    xirr: null,
  } as Lot
}

function holding(ticker: string, gainPct: number | null, lots: Lot[] = []): Holding {
  return {
    ticker,
    name: null,
    currency: 'USD',
    units: Decimal.from(1),
    cost: Decimal.from(100),
    value: Decimal.from(100),
    weight: null,
    unrealizedGain: Decimal.from(0),
    unrealizedGainPct: gainPct,
    lastPrice: Decimal.from(100),
    lastPriceDate: new Date('2026-12-01T00:00:00'),
    assetClass: 'etf',
    assetClassOverride: null,
    weightedDaysOpen: 10,
    xirr: null,
    lots,
    baskets: [],
  }
}

// SPY: rising on all three (A). QQQ: falling on all three (C). IWM: rising
// return, Vigor 80, Conviction −1 (B). DIA: no Conviction (—).
const HOLDINGS = [
  holding('SPY', 0.1, [lot('2026-01-02'), lot('2026-03-02')]),
  holding('QQQ', -0.05),
  holding('IWM', 0.2),
  holding('DIA', 0.3),
]
const VIGOR = { SPY: vigorOf(60), QQQ: vigorOf(40), IWM: vigorOf(80), DIA: vigorOf(70) }
const CONVICTIONS: Record<string, ConvictionValue> = { SPY: 1, QQQ: -1, IWM: -1 }
const GROUP: AssetClassSubtotal = {
  assetClass: 'etf',
  count: 4,
  invested: Decimal.from(400),
  portfolioValue: Decimal.from(400),
  unrealizedGain: Decimal.from(0),
  unrealizedGainPct: null,
  weightedDaysOpen: 10,
  weight: 1,
  tickers: HOLDINGS.map((h) => h.ticker),
}

/** Member indicator sets with a given Momentum Score. */
const withMomentum = (symbol: string, score: number) => {
  const ind = buildTickerIndicators(symbol, calendarCloses(0.1), null)
  return { ...ind, momentum: { ...ind.momentum, score } }
}

async function setup() {
  const convictionRepo = new InMemoryConvictionRepository()
  for (const [symbol, value] of Object.entries(CONVICTIONS)) await convictionRepo.setConviction(symbol, value)
  const convictionStore = new ConvictionStore(convictionRepo)
  await convictionStore.scopeToUser(1)
  const thresholdRepo = new InMemoryVigorThresholdRepository()
  const vigorThresholdStore = new VigorThresholdStore(thresholdRepo)
  const container = {
    indicatorStore: {
      indicators$: observable([withMomentum('SPY', 0.05), withMomentum('QQQ', -0.02), withMomentum('IWM', 0.01)]),
      loading$: observable(false),
    },
    routerStore: { navigate: vi.fn() },
    convictionStore,
    vigorStore: { vigor$: observable(VIGOR), loading$: observable(false) },
    tickerStore: { tickers$: observable([]) },
    vigorThresholdStore,
  } as unknown as AppContainer

  const Holdings = observer(function Holdings() {
    const setting = useGradeSetting('portfolio', 1)
    return (
      <HoldingsTable
        holdings={HOLDINGS}
        assetClasses={[GROUP]}
        currency="USD"
        yearlyTarget={0.3}
        onOverride={vi.fn(async () => {})}
        gradeSetting={setting}
      />
    )
  })
  const members: BasketMember[] = ['SPY', 'QQQ', 'IWM'].map((symbol) => ({ symbol, name: null, heldIn: [] }))
  const render$ = async (which: 'holdings' | 'members') => {
    await act(async () => {
      render(
        <ContainerProvider container={container}>
          {which === 'holdings' ? (
            <Holdings />
          ) : (
            <BasketMembersTable members={members} yearlyTarget={0.3} onOpenPortfolio={() => {}} />
          )}
        </ContainerProvider>,
      )
    })
  }
  return { render$, thresholdRepo }
}

const gradeOfRow = (symbol: string) => {
  const row = screen.getByText(symbol).closest('tr') as HTMLElement
  return within(row).getByLabelText(/Grade/).textContent
}

const openHeader = () => fireEvent.click(screen.getByRole('button', { name: 'Grade rule and Vigor Threshold' }))

describe('gradeChoiceField', () => {
  it('offers A, B, C or no Grade', async () => {
    const { gradeChoiceField } = await import('../gradeColumn')
    const { gradeOf, resolveVigorThreshold } = await import('../../../domain/grade/grade')
    const field = gradeChoiceField((g: ReturnType<typeof gradeOf>) => g)
    const t = resolveVigorThreshold({ base: 'fixed50', margin: 0 }, [])
    expect(field.values(gradeOf({ return: 0.1, vigor: 60, conviction: 1 }, t))).toEqual(['A'])
    expect(field.values(gradeOf({ return: null, vigor: 60, conviction: 1 }, t))).toEqual(['none'])
    expect(field.labelOf?.('none')).toBe('No Grade')
  })
})

describe('Grade column', () => {
  beforeEach(() => localStorage.clear())

  it('grades each Holding from its Unrealized Gain, Vigor and Conviction', async () => {
    const { render$ } = await setup()
    await render$('holdings')
    expect(['SPY', 'QQQ', 'IWM', 'DIA'].map(gradeOfRow)).toEqual(['A', 'C', 'B', '—'])
  })

  it('breaks a Grade down on hover', async () => {
    const { render$ } = await setup()
    await render$('holdings')
    const row = screen.getByText('IWM').closest('tr') as HTMLElement
    fireEvent.mouseEnter(within(row).getByLabelText(/Grade/))
    const tip = screen.getByRole('tooltip')
    expect(tip).toHaveTextContent('Grade B: on watch')
    expect(tip).toHaveTextContent('Return (Unrealized Gain)+20.0%▲ rising')
    expect(tip).toHaveTextContent('Vigor80▲ rising · vs 50')
    expect(tip).toHaveTextContent('Conviction−1▼ falling')
    expect(tip).toHaveTextContent('Return vs Vigor▲ agree, rising')
    expect(tip).toHaveTextContent('Return vs Convictiondisagree')
  })

  it('says what is missing', async () => {
    const { render$ } = await setup()
    await render$('holdings')
    const row = screen.getByText('DIA').closest('tr') as HTMLElement
    const chip = within(row).getByLabelText('No Grade: missing Conviction')
    fireEvent.mouseEnter(chip)
    expect(screen.getByRole('tooltip')).toHaveTextContent('Conviction—none set')
  })

  it('counts the Grades in the header', async () => {
    const { render$ } = await setup()
    await render$('holdings')
    openHeader()
    expect(screen.getByRole('tooltip')).toHaveTextContent('1 A · 1 B · 1 C · 1 —')
    expect(screen.getByRole('tooltip')).toHaveTextContent('Vigor Threshold: 50')
  })

  it('applies and saves a margin', async () => {
    const { render$, thresholdRepo } = await setup()
    await render$('holdings')
    openHeader()
    await act(async () => {
      fireEvent.change(screen.getByLabelText('Vigor Threshold margin'), { target: { value: '15' } })
    })
    // SPY's 60 is inside 50 ± 15 now: neutral, so a B; QQQ's 40 too.
    expect(gradeOfRow('SPY')).toBe('B')
    expect(gradeOfRow('QQQ')).toBe('B')
    expect(await thresholdRepo.fetchThreshold({ kind: 'portfolio', id: 1 })).toEqual({ base: 'fixed50', margin: 15 })
  })

  it('centres on the Holdings’ average Vigor', async () => {
    const { render$ } = await setup()
    await render$('holdings')
    openHeader()
    await act(async () => {
      fireEvent.change(screen.getByLabelText('Vigor Threshold centre'), { target: { value: 'average' } })
    })
    // The average of 60, 40, 80 and 70 is 62.5: SPY's 60 now reads falling.
    expect(screen.getByRole('tooltip')).toHaveTextContent('Holdings’ average 62.5')
    expect(gradeOfRow('SPY')).toBe('B')
    expect(gradeOfRow('IWM')).toBe('B')
  })

  it('sorts by Grade, A above B above C, no Grade last', async () => {
    const { render$ } = await setup()
    await render$('holdings')
    const order = () =>
      ['SPY', 'QQQ', 'IWM', 'DIA'].sort(
        (a, b) =>
          screen.getAllByRole('row').indexOf(screen.getByText(a).closest('tr') as HTMLElement) -
          screen.getAllByRole('row').indexOf(screen.getByText(b).closest('tr') as HTMLElement),
      )
    fireEvent.click(screen.getByRole('columnheader', { name: /^Grade/ }))
    const once = order()
    fireEvent.click(screen.getByRole('columnheader', { name: /^Grade/ }))
    const twice = order()
    expect([once, twice]).toContainEqual(['SPY', 'IWM', 'QQQ', 'DIA'])
    expect([once, twice]).toContainEqual(['QQQ', 'IWM', 'SPY', 'DIA'])
  })

  it('leaves Lot rows blank', async () => {
    const { render$ } = await setup()
    await render$('holdings')
    fireEvent.click(screen.getByRole('button', { name: 'Show the 2 Lots of SPY' }))
    const lotRows = screen.getAllByText(/^Lot /).map((cell) => cell.closest('tr') as HTMLElement)
    for (const row of lotRows) expect(within(row).queryByLabelText(/Grade/)).toBeNull()
    // The Lot rows still span the whole table.
    const header = screen.getAllByRole('columnheader').length
    const cells = (row: HTMLElement) =>
      Array.from(row.querySelectorAll('td')).reduce((n, td) => n + (td.colSpan || 1), 0)
    expect(cells(lotRows[0])).toBe(header)
    const subtotal = screen.getByText(/4 Holdings/).closest('tr') as HTMLElement
    expect(cells(subtotal)).toBe(header)
  })

  it('grades Basket members from their Momentum Score', async () => {
    const { render$ } = await setup()
    await render$('members')
    expect(['SPY', 'QQQ', 'IWM'].map(gradeOfRow)).toEqual(['A', 'C', 'B'])
    const row = screen.getByText('SPY').closest('tr') as HTMLElement
    fireEvent.mouseEnter(within(row).getByLabelText(/Grade/))
    expect(screen.getByRole('tooltip')).toHaveTextContent('Return (Momentum Score)+5.0%')
  })
})
