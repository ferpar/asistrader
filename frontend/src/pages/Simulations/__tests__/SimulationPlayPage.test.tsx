import { describe, expect, it } from 'vitest'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { observable } from '@legendapp/state'
import { ContainerProvider } from '../../../container/ContainerContext'
import type { AppContainer } from '../../../container/types'
import { BenchmarkStore } from '../../../domain/benchmark/BenchmarkStore'
import type { IBenchmarkRepository } from '../../../domain/benchmark/IBenchmarkRepository'
import type { RadarPreset } from '../../../domain/radar/types'
import { RouterStore } from '../../../domain/router/RouterStore'
import { Decimal } from '../../../domain/shared/Decimal'
import { SimulationPlayStore } from '../../../domain/simulation/SimulationPlayStore'
import { SimulationStore } from '../../../domain/simulation/SimulationStore'
import { mapSimulatedRadar } from '../../../domain/simulation/simulatedRadar'
import {
  InMemorySimulationPlayRepository,
  emptyPortfolio,
  type PlayedSimulation,
} from '../../../domain/simulation/testing/InMemorySimulationPlayRepository'
import { InMemorySimulationRepository } from '../../../domain/simulation/testing/InMemorySimulationRepository'
import { blindCardDTO, cardDTO, radarDTO } from '../../../domain/simulation/testing/cardFixtures'
import { REVEAL, blindStored, simulationFixture } from '../../../domain/simulation/testing/fixtures'
import type { Simulation } from '../../../domain/simulation/types'
import { isPlayable } from '../../../domain/simulation/play'
import { SelectionRuleStore } from '../../../domain/selectionRule/SelectionRuleStore'
import { InMemorySelectionRuleRepository } from '../../../domain/selectionRule/testing/InMemorySelectionRuleRepository'
import type { IRadarPresetRepository } from '../../../domain/radar/IRadarPresetRepository'
import { SimulationsPage } from '../SimulationsPage'

const ISO_DATE = /\d{4}-\d{2}-\d{2}/
const BEARISH = { ...cardDTO().sma, structure: '4321', bullish_score: 0 }

const blindRadar = () =>
  mapSimulatedRadar(
    radarDTO({
      date: null,
      instruments: [blindCardDTO('Instrument 17'), blindCardDTO('Instrument 3', { sma: BEARISH })],
      benchmark: blindCardDTO('Benchmark A', { momentum: null, clean_momentum: null }),
    }),
  )

const namedRadar = () =>
  mapSimulatedRadar(
    radarDTO({
      instruments: [cardDTO(), cardDTO({ id: 'EURO', symbol: 'EURO', name: 'Euro Co', sma: BEARISH })],
    }),
  )

function blindPlayed(overrides: Partial<PlayedSimulation> = {}): PlayedSimulation {
  const reviewed = blindStored()
  return {
    simulation: simulationFixture({ sessionsElapsed: 5 }),
    radar: blindRadar(),
    portfolio: { ...emptyPortfolio(), cash: Decimal.from(9000), availableCash: Decimal.from(9000), holdings: reviewed.portfolio.holdings },
    transactions: reviewed.transactions,
    performance: reviewed.performance,
    horizonSessions: 63,
    ...overrides,
  }
}

function namedPlayed(): PlayedSimulation {
  const simulation: Simulation = simulationFixture({
    mode: 'named',
    benchmark: '^GSPC',
    startDate: '2019-02-26',
    simulationDate: '2019-03-05',
    horizonDate: '2019-05-24',
  })
  const holding = { ...blindStored().portfolio.holdings[0], instrument: 'ACME', symbol: 'ACME', name: 'Acme Corp', units: Decimal.from(12) }
  return { simulation, radar: namedRadar(), portfolio: { ...emptyPortfolio(), holdings: [holding] }, horizonSessions: 63 }
}

const PRESETS: RadarPreset[] = [
  { id: 1, name: 'Bearish only', config: { ticker: { structure: 'bearish' } }, createdAt: '', updatedAt: '' },
  {
    id: 2,
    name: 'Open trades',
    config: { ticker: { activity: 'hasOpen' }, trade: { status: 'open' }, sort: { key: 'biggestWinner', dir: 'desc' } },
    createdAt: '',
    updatedAt: '',
  },
]

function renderPlay(played: PlayedSimulation, page: string | null = String(played.simulation.id)) {
  const playRepo = new InMemorySimulationPlayRepository([played])
  // The review reads the same Simulation (the detail page decides to play it).
  const reviewRepo = new InMemorySimulationRepository([{ ...blindStored(), simulation: played.simulation }])
  const benchmarkRepo = {
    fetchBenchmarks: async () => [
      { symbol: '^GSPC', name: 'S&P 500', currency: 'USD', listingCountry: 'US', tradingViewCode: null, isin: null, description: null },
      { symbol: '^STOXX50E', name: 'Euro Stoxx 50', currency: 'EUR', listingCountry: null, tradingViewCode: null, isin: null, description: null },
    ],
  } as unknown as IBenchmarkRepository
  const router = new RouterStore()
  const container = {
    simulationStore: new SimulationStore(reviewRepo, 10),
    simulationPlayStore: new SimulationPlayStore(playRepo, 10),
    routerStore: router,
    radarStore: { presets$: observable(PRESETS), loadPresets: async () => undefined },
    benchmarkStore: new BenchmarkStore(benchmarkRepo),
    selectionRuleStore: new SelectionRuleStore(new InMemorySelectionRuleRepository(), {
      fetchPresets: async () => PRESETS,
    } as unknown as IRadarPresetRepository),
  } as unknown as AppContainer
  const view = render(
    <ContainerProvider container={container}>
      <SimulationsPage simulationId={page} />
    </ContainerProvider>,
  )
  return { playRepo, reviewRepo, router, ...view }
}

const cardIds = () => screen.getAllByTestId(/^card-Instrument/).map((c) => c.dataset.testid)

describe('playing a Simulation', () => {
  it("opens the user's running Simulation on its Radar, pending until the worker stores it", async () => {
    const played = blindPlayed({ radar: { status: 'pending', sessionsElapsed: 5 } })
    const { playRepo } = renderPlay(played)

    expect(await screen.findByRole('status')).toHaveTextContent('Computing the Radar')
    playRepo.find(1).radar = blindRadar()
    expect(await screen.findByTestId('card-Instrument 17')).toBeTruthy()
    expect(screen.queryByRole('status')).toBeNull()
  })

  it("draws the server's cards with the Radar's sections and no Trades, giving nothing of a Blind one away", async () => {
    const { container } = renderPlay(blindPlayed())

    const card = await screen.findByTestId('card-Instrument 17')
    for (const section of ['SMA Structure', 'Avg Daily Change', 'Momentum Score', 'RSI (14)']) {
      expect(within(card).getByText(section)).toBeTruthy()
    }
    expect(within(card).getByText(/Bearish · moderate/)).toBeTruthy()
    expect(within(card).getByText('▼ 21 sessions ago → 2 sessions ago')).toBeTruthy()
    const clean = within(card).getByTestId('clean-momentum')
    expect(clean).toHaveTextContent('11.0%')
    expect(clean).toHaveTextContent('1M0.50')
    expect(clean).toHaveTextContent('1Y0.95')
    // The Benchmark's card, without a Momentum Score or Clean Momentum.
    const benchmark = screen.getByTestId('card-Benchmark A')
    expect(within(benchmark).queryByText('Momentum Score')).toBeNull()
    expect(within(benchmark).queryByTestId('clean-momentum')).toBeNull()
    // Nothing about Trades.
    expect(screen.queryByText('+ New Trade')).toBeNull()
    expect(screen.queryByTitle('plan / ordered / open / closed')).toBeNull()
    expect(screen.queryByRole('group', { name: 'Activity' })).toBeNull()
    expect(container.textContent).not.toMatch(ISO_DATE)
    expect(container.textContent).not.toContain('ACME')
  })

  it("applies the user's Radar Presets and the card filters, setting a Preset's trade settings aside", async () => {
    renderPlay(blindPlayed())
    await screen.findByTestId('card-Instrument 17')
    expect(cardIds()).toEqual(['card-Instrument 17', 'card-Instrument 3'])

    const preset = screen.getByLabelText('Radar Preset')
    fireEvent.change(preset, { target: { value: '1' } })
    expect(cardIds()).toEqual(['card-Instrument 3'])

    fireEvent.change(preset, { target: { value: '2' } })
    expect(cardIds()).toEqual(['card-Instrument 17', 'card-Instrument 3'])

    fireEvent.change(screen.getByLabelText('Search tickers'), { target: { value: 'instrument 3' } })
    expect(cardIds()).toEqual(['card-Instrument 3'])
  })

  it('buys by amount from a card, with a Rationale, and shows the order pending', async () => {
    const { playRepo } = renderPlay(blindPlayed())
    const card = await screen.findByTestId('card-Instrument 3')

    fireEvent.click(within(card).getByRole('button', { name: 'Buy Instrument 3' }))
    const form = screen.getByRole('form', { name: 'Buy Instrument 3' })
    fireEvent.change(within(form).getByLabelText(/Amount/), { target: { value: '2500' } })
    fireEvent.change(within(form).getByLabelText(/Rationale/), { target: { value: 'Oversold bounce' } })
    fireEvent.click(within(form).getByRole('button', { name: 'Place Buy' }))

    await waitFor(() => expect(screen.queryByRole('form', { name: 'Buy Instrument 3' })).toBeNull())
    const row = screen.getByText('Oversold bounce').closest('tr') as HTMLElement
    expect(within(row).getByText('Instrument 3')).toBeTruthy()
    expect(playRepo.find(1).portfolio.pendingOrders[0]).toMatchObject({ side: 'buy', instrument: 'Instrument 3' })
    expect(playRepo.find(1).portfolio.pendingOrders[0].amount?.toNumber()).toBe(2500)
  })

  it('sells a share of a Blind holding, and cancels it again', async () => {
    const { playRepo } = renderPlay(blindPlayed())
    await screen.findByTestId('card-Instrument 17')

    fireEvent.click(screen.getAllByRole('button', { name: 'Sell Instrument 17' })[0])
    const form = screen.getByRole('form', { name: 'Sell Instrument 17' })
    fireEvent.change(within(form).getByLabelText(/Share of the holding/), { target: { value: '25' } })
    fireEvent.click(within(form).getByRole('button', { name: 'Place Sell' }))

    await screen.findByText('25% of the holding')
    expect(playRepo.find(1).portfolio.pendingOrders[0].fraction).toBe(0.25)

    const [order] = playRepo.find(1).portfolio.pendingOrders
    fireEvent.click(screen.getByRole('button', { name: `Cancel order ${order.id}` }))
    await waitFor(() => expect(screen.queryByText('25% of the holding')).toBeNull())
  })

  it('sells units of a Named holding, with real names and dates', async () => {
    const { playRepo } = renderPlay(namedPlayed())
    const card = await screen.findByTestId('card-ACME')
    expect(within(card).getByText('Acme Corp')).toBeTruthy()
    expect(screen.getByText(/2019-03-05 \(Horizon 2019-05-24\)/)).toBeTruthy()

    fireEvent.click(within(card).getByRole('button', { name: 'Sell ACME' }))
    const form = screen.getByRole('form', { name: 'Sell ACME' })
    expect((within(form).getByLabelText('Units') as HTMLInputElement).value).toBe('12')
    fireEvent.change(within(form).getByLabelText('Units'), { target: { value: '5' } })
    fireEvent.click(within(form).getByRole('button', { name: 'Place Sell' }))

    await screen.findByText('5 units')
    expect(playRepo.find(1).portfolio.pendingOrders[0].units?.toNumber()).toBe(5)
  })

  it('keeps the Transactions with their Rationales and the Performance Index while playing', async () => {
    const { container } = renderPlay(blindPlayed())
    await screen.findByTestId('card-Instrument 17')

    const transactions = screen.getByRole('heading', { name: 'Transactions' }).closest('section') as HTMLElement
    const buy = within(transactions).getByText('Strong momentum, RSI turning up').closest('tr') as HTMLElement
    expect(within(buy).getByText('Session 1')).toBeTruthy()
    expect(within(buy).getByText('Instrument 17')).toBeTruthy()
    expect(screen.getByRole('img', { name: /Performance Index/ })).toBeTruthy()
    expect(container.textContent).not.toMatch(ISO_DATE)
  })

  it("shows the server's reason when a choice is refused", async () => {
    renderPlay(blindPlayed())
    await screen.findByTestId('card-Instrument 17')

    fireEvent.change(screen.getByLabelText('Sessions to advance'), { target: { value: '2' } })
    fireEvent.click(screen.getByRole('button', { name: 'Advance' }))

    expect(await screen.findByText(/at least 5 sessions/)).toBeTruthy()
  })

  it('advances the clock to a new Simulation Date, whose Radar is pending again', async () => {
    const { playRepo } = renderPlay(blindPlayed())
    await screen.findByTestId('card-Instrument 17')

    fireEvent.click(screen.getByRole('button', { name: 'Advance' }))

    expect(await screen.findByRole('status')).toHaveTextContent('Computing the Radar')
    expect(screen.getAllByText(/Session 10/).length).toBeGreaterThan(0)
    playRepo.find(1).radar = blindRadar()
    expect(await screen.findByTestId('card-Instrument 17')).toBeTruthy()
  })

  it('moves to the review at the Horizon, revealing until the Reveal is stored, then shows it', async () => {
    const played = blindPlayed()
    const { reviewRepo } = renderPlay(played)
    await screen.findByTestId('card-Instrument 17')
    reviewRepo.simulations[0].simulation = { ...played.simulation, status: 'revealing', sessionsElapsed: 63 }

    fireEvent.click(screen.getByRole('button', { name: 'Advance to the Horizon' }))

    expect(await screen.findByText(/the Reveal is being computed/)).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Advance' })).toBeNull()
    // The worker stores the Reveal: the review, reading again, shows it.
    reviewRepo.simulations[0] = {
      ...reviewRepo.simulations[0],
      simulation: { ...reviewRepo.simulations[0].simulation, status: 'revealed' },
      reveal: REVEAL,
    }
    expect(await screen.findByRole('heading', { name: 'Reveal' })).toBeTruthy()
    expect(screen.queryByText(/the Reveal is being computed/)).toBeNull()
  })

  it("only reviews an agent's running Simulation", async () => {
    renderPlay(
      blindPlayed({
        simulation: simulationFixture({ player: { kind: 'agent', apiKeyId: 7, selectionRuleId: null, name: 'Claude' } }),
      }),
    )

    expect(await screen.findByText(/shown exactly as Claude sees it/)).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Advance' })).toBeNull()
  })

  it("never plays a Backtest: its choices are its Selection Rule's", async () => {
    const backtest = simulationFixture({
      mode: 'named',
      player: { kind: 'selection_rule', apiKeyId: null, selectionRuleId: 3, name: 'Steepest two' },
      backtest: { presetName: 'Rising', topN: 2, rebalanceSessions: 5 },
    })
    expect(isPlayable(backtest)).toBe(false)
    expect(isPlayable({ ...backtest, player: { ...backtest.player, kind: 'user', selectionRuleId: null } })).toBe(false)

    renderPlay(blindPlayed({ simulation: backtest }))

    expect(await screen.findByText(/Backtest: top 2 of Rising/)).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Advance' })).toBeNull()
    expect(screen.queryByRole('button', { name: /Buy/ })).toBeNull()
  })
})

describe('starting a Simulation', () => {
  it('starts a Named one with its Benchmark and date, then opens it', async () => {
    const { playRepo, router } = renderPlay(blindPlayed(), null)

    fireEvent.click(await screen.findByRole('button', { name: '+ Start a Simulation' }))
    const form = screen.getByRole('form', { name: 'Start a Simulation' })
    // A Blind one's date is chosen for it.
    expect(within(form).queryByLabelText('Start date')).toBeNull()

    fireEvent.click(within(form).getByLabelText('Named'))
    fireEvent.change(within(form).getByLabelText('Horizon'), { target: { value: '6' } })
    const benchmark = within(form).getByLabelText('Benchmark')
    await within(benchmark as HTMLElement).findByText('Euro Stoxx 50 (^STOXX50E)')
    fireEvent.change(benchmark, { target: { value: '^STOXX50E' } })
    fireEvent.change(within(form).getByLabelText('Start date'), { target: { value: '2018-01-15' } })
    fireEvent.change(within(form).getByLabelText('Capital'), { target: { value: '5000' } })
    fireEvent.change(within(form).getByLabelText(/Fee/), { target: { value: '0.2' } })
    fireEvent.click(within(form).getByRole('button', { name: 'Start' }))

    await waitFor(() => expect(router.path$.get()).toBe('/portfolio/simulations/2'))
    expect(playRepo.started).toEqual([
      {
        mode: 'named',
        horizonMonths: 6,
        benchmark: '^STOXX50E',
        currency: null,
        capital: 5000,
        fee: 0.002,
        startDate: '2018-01-15',
      },
    ])
  })

  it('starts a Blind one on a Benchmark of the user\'s choice', async () => {
    const { playRepo } = renderPlay(blindPlayed(), null)

    fireEvent.click(await screen.findByRole('button', { name: '+ Start a Simulation' }))
    const form = screen.getByRole('form', { name: 'Start a Simulation' })
    const benchmark = within(form).getByLabelText('Benchmark')
    await within(benchmark as HTMLElement).findByText('Euro Stoxx 50 (^STOXX50E)')
    fireEvent.change(benchmark, { target: { value: '^STOXX50E' } })
    fireEvent.click(within(form).getByRole('button', { name: 'Start' }))

    await waitFor(() => expect(playRepo.started).toHaveLength(1))
    expect(playRepo.started[0]).toMatchObject({ mode: 'blind', benchmark: '^STOXX50E', startDate: null })
  })

  it("starts a Blind one with the server's defaults", async () => {
    const { playRepo } = renderPlay(blindPlayed(), null)

    fireEvent.click(await screen.findByRole('button', { name: '+ Start a Simulation' }))
    fireEvent.click(within(screen.getByRole('form', { name: 'Start a Simulation' })).getByRole('button', { name: 'Start' }))

    await waitFor(() => expect(playRepo.started).toHaveLength(1))
    expect(playRepo.started[0]).toEqual({
      mode: 'blind',
      horizonMonths: 3,
      benchmark: null,
      currency: null,
      capital: null,
      fee: null,
      startDate: null,
    })
  })
})
