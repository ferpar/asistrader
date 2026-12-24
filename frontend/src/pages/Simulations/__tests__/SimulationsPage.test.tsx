import { describe, expect, it } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import { ContainerProvider } from '../../../container/ContainerContext'
import type { AppContainer } from '../../../container/types'
import { RouterStore } from '../../../domain/router/RouterStore'
import { SimulationStore } from '../../../domain/simulation/SimulationStore'
import {
  InMemorySimulationRepository,
  type StoredSimulation,
} from '../../../domain/simulation/testing/InMemorySimulationRepository'
import { REVEAL, TRAINING_RECORD, blindStored } from '../../../domain/simulation/testing/fixtures'
import { SelectionRuleStore } from '../../../domain/selectionRule/SelectionRuleStore'
import { InMemorySelectionRuleRepository } from '../../../domain/selectionRule/testing/InMemorySelectionRuleRepository'
import type { IRadarPresetRepository } from '../../../domain/radar/IRadarPresetRepository'
import { SimulationsPage } from '../SimulationsPage'

const presetRepo = {
  fetchPresets: async () => [{ id: 1, name: 'Rising', config: {}, createdAt: '', updatedAt: '' }],
} as unknown as IRadarPresetRepository

const ISO_DATE = /\d{4}-\d{2}-\d{2}/

function renderPage(simulationId: string | null, stored: StoredSimulation[], record = TRAINING_RECORD) {
  const repo = new InMemorySimulationRepository(stored, record)
  const container = {
    simulationStore: new SimulationStore(repo),
    selectionRuleStore: new SelectionRuleStore(new InMemorySelectionRuleRepository({ 1: 'Rising' }), presetRepo),
    routerStore: new RouterStore(),
  } as unknown as AppContainer
  const view = render(
    <ContainerProvider container={container}>
      <SimulationsPage simulationId={simulationId} />
    </ContainerProvider>,
  )
  return { repo, ...view }
}

const revealed = () =>
  blindStored(
    {
      id: 2,
      status: 'revealed',
      sessionsElapsed: 5,
      player: { kind: 'agent', apiKeyId: 7, selectionRuleId: null, name: 'Claude' },
      reveal: {
        totalReturn: 0.02,
        baselines: [
          { kind: 'benchmark', measure: 'price_return', applicable: true, totalReturn: 0.01, excessReturn: 0.01 },
          { kind: 'equal_weight_universe', measure: 'total_return', applicable: true, totalReturn: 0.03, excessReturn: -0.01 },
          { kind: 'top_vigor', measure: 'total_return', applicable: false, totalReturn: null, excessReturn: null },
        ],
      },
    },
    REVEAL,
  )

describe('the Simulations list', () => {
  it('lists Simulations across Players with status, Horizon, mode and, once revealed, excess returns', async () => {
    renderPage(null, [blindStored({ id: 1 }), revealed()])

    const running = (await screen.findByRole('button', { name: '#1' })).closest('tr') as HTMLElement
    expect(within(running).getByText('You')).toBeTruthy()
    expect(within(running).getByText('Running')).toBeTruthy()
    expect(within(running).getByText('Blind')).toBeTruthy()
    expect(within(running).getByText('3 months')).toBeTruthy()
    expect(within(running).queryByText(/%/)).toBeNull()

    const done = screen.getByRole('button', { name: '#2' }).closest('tr') as HTMLElement
    expect(within(done).getByText('Claude')).toBeTruthy()
    expect(within(done).getByText('Revealed')).toBeTruthy()
    expect(within(done).getAllByText('+1.00%')).toHaveLength(1)
    expect(within(done).getByText('-1.00%')).toBeTruthy()
    expect(within(done).getByText('n/a')).toBeTruthy()
    // The Benchmark is named a price return wherever it shows.
    const list = done.closest('table') as HTMLElement
    expect(within(list).getByRole('columnheader', { name: 'vs Benchmark (price return)' })).toBeTruthy()
  })

  it('summarises the Training Record per Player by Horizon, failed Reveals listed not scored', async () => {
    renderPage(null, [])

    const you = await screen.findByTestId('record-You')
    const row = within(you).getByText('3 months').closest('tr') as HTMLElement
    expect(within(row).getByText('1 failed')).toBeTruthy()
    expect(within(row).getByText('+6.00%')).toBeTruthy()
    expect(within(row).getByText('+1.50%')).toBeTruthy()
    expect(within(row).getAllByText('beat 1/2 (50%)')).toHaveLength(2)
    expect(within(row).getByText('beat 1/1 (100%)')).toBeTruthy()
    expect(within(you).getByText(/Simulation #9 \(3 months\), not scored: The Reveal couldn't be computed/)).toBeTruthy()

    const old = screen.getByTestId('record-Old agent')
    expect(within(old).getByText('(revoked)')).toBeTruthy()
    expect(within(old).getByText('No Reveals yet.')).toBeTruthy()
    expect(within(you).getByRole('columnheader', { name: 'vs Benchmark (price return)' })).toBeTruthy()
    // One scoring method: not named.
    expect(within(you).queryByRole('columnheader', { name: 'Method' })).toBeNull()
  })

  it("records a Selection Rule's Backtests under the rule, a deleted rule marked", async () => {
    renderPage(null, [], {
      players: [
        ...TRAINING_RECORD.players,
        {
          player: { kind: 'selection_rule', apiKeyId: null, selectionRuleId: 3, name: 'Steepest two', revoked: false, deleted: true },
          horizons: [],
        },
      ],
    })

    const rule = await screen.findByTestId('record-Rule: Steepest two')
    expect(within(rule).getByText('(deleted)')).toBeTruthy()
    expect(within(rule).queryByText('(revoked)')).toBeNull()
  })

  it('keeps Reveals scored by different methods apart, naming the method', async () => {
    const [you, old] = TRAINING_RECORD.players
    const record = {
      players: [{ ...you, horizons: [...you.horizons, { ...you.horizons[0], methodVersion: 2, failed: 0, simulations: [] }] }, old],
    }
    renderPage(null, [], record)

    const table = await screen.findByTestId('record-You')
    expect(within(table).getByRole('columnheader', { name: 'Method' })).toBeTruthy()
    expect(within(table).getByText('v1')).toBeTruthy()
    expect(within(table).getByText('v2')).toBeTruthy()
  })
})

describe('a Simulation', () => {
  it('says a bad id is not found', () => {
    renderPage('nope', [])
    expect(screen.getByRole('heading', { name: 'Simulation not found' })).toBeTruthy()
  })

  it("shows an agent's running Blind Simulation only as its Player sees it", async () => {
    // The user's own running Simulations open to be played (SimulationPlayPage.test.tsx).
    const { container, repo } = renderPage('1', [blindStored({ player: { kind: 'agent', apiKeyId: 7, selectionRuleId: null, name: 'Claude' } })])

    await screen.findByRole('heading', { name: 'Holdings' })
    expect(screen.getAllByText('Instrument 17').length).toBeGreaterThan(0)
    // The Rationale beside its Transaction, on a session count.
    const buy = screen.getByText('Strong momentum, RSI turning up').closest('tr') as HTMLElement
    expect(within(buy).getByText('Session 1')).toBeTruthy()
    expect(within(buy).getByText('Buy')).toBeTruthy()
    expect(within(buy).getByText('Instrument 17')).toBeTruthy()
    // Nothing disclosed: no Reveal asked for, no date, no Symbol.
    expect(repo.revealReads).toBe(0)
    expect(container.textContent).not.toMatch(ISO_DATE)
    expect(container.textContent).not.toContain('ACME')
    expect(screen.queryByRole('heading', { name: 'Reveal' })).toBeNull()
    expect(screen.getByRole('img', { name: /Performance Index/ })).toBeTruthy()
    // A pending order, with its Rationale.
    const pending = screen.getByText('Taking half off after the run-up').closest('tr') as HTMLElement
    expect(within(pending).getByText('Sell')).toBeTruthy()
    expect(within(pending).getByText('50% of the holding')).toBeTruthy()
    expect(within(pending).getByText('Session 5')).toBeTruthy()
  })

  it('shows a revealed Simulation with its disclosures and the Reveal chart against the three baselines', async () => {
    renderPage('2', [revealed()])

    await screen.findByRole('heading', { name: 'Reveal' })
    // The disclosed dates, Benchmark and instruments.
    const period = screen.getByText(/^From/)
    expect(period.textContent).toBe('From 2019-06-03 to 2019-06-10, against ^GSPC (S&P 500) — shown as Benchmark A.')
    expect(screen.getByRole('cell', { name: 'Instrument 17' })).toBeTruthy()
    const buy = screen.getByText('Strong momentum, RSI turning up').closest('tr') as HTMLElement
    expect(within(buy).getByText('ACME · Acme Corp')).toBeTruthy()
    expect(within(buy).getByText('2019-06-04')).toBeTruthy()
    // The chart: the Simulated Portfolio against the Benchmark (a price return)
    // and the equal-weight universe; the top N by Vigor n/a, nothing bought.
    const chart = screen.getByRole('img', { name: /Reveal: Simulated Portfolio against the baselines/ })
    expect(chart.getAttribute('aria-label')).toContain('Benchmark ^GSPC (price return)')
    expect(chart.getAttribute('aria-label')).toContain('Equal-weight universe')
    expect(chart.getAttribute('aria-label')).not.toContain('Vigor')
    expect(screen.getByText('n/a')).toBeTruthy()
    expect(screen.getByText('Nothing was bought')).toBeTruthy()
    expect(screen.getByText('Benchmark: price return.')).toBeTruthy()
    // An order that wasn't filled, disclosed with its Rationale.
    const unfilled = screen.getByText('Adding on the pullback').closest('tr') as HTMLElement
    expect(within(unfilled).getByText('2019-06-07')).toBeTruthy()
    expect(within(unfilled).getByText('Unfilled')).toBeTruthy()
    expect(within(unfilled).getByText('No session to fill at before the Horizon')).toBeTruthy()
    expect(within(unfilled).getByText('ACME')).toBeTruthy()
  })

  it("shows why a Simulation's Reveal failed", async () => {
    renderPage('3', [blindStored({ id: 3, status: 'reveal_failed' }, { status: 'failed', failure: "The Reveal couldn't be computed" })])

    expect(await screen.findByText(/isn't counted in the Training Record: The Reveal couldn't be computed/)).toBeTruthy()
    expect(screen.queryByRole('heading', { name: 'Reveal' })).toBeNull()
  })
})
