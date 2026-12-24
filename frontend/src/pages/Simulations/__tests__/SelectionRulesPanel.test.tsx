import { describe, expect, it } from 'vitest'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { ContainerProvider } from '../../../container/ContainerContext'
import type { AppContainer } from '../../../container/types'
import { RouterStore } from '../../../domain/router/RouterStore'
import { SelectionRuleStore } from '../../../domain/selectionRule/SelectionRuleStore'
import { InMemorySelectionRuleRepository } from '../../../domain/selectionRule/testing/InMemorySelectionRuleRepository'
import type { IRadarPresetRepository } from '../../../domain/radar/IRadarPresetRepository'
import type { SelectionRule } from '../../../domain/selectionRule/types'
import { SelectionRulesPanel } from '../SelectionRulesPanel'

const presetRepo = {
  fetchPresets: async () => [
    { id: 1, name: 'Rising', config: {}, createdAt: '', updatedAt: '' },
    { id: 2, name: 'Oversold', config: {}, createdAt: '', updatedAt: '' },
  ],
} as unknown as IRadarPresetRepository

function renderPanel(rules: SelectionRule[] = []) {
  const repo = new InMemorySelectionRuleRepository({ 1: 'Rising', 2: 'Oversold' })
  repo.rules.push(...rules)
  const router = new RouterStore()
  const container = {
    selectionRuleStore: new SelectionRuleStore(repo, presetRepo),
    routerStore: router,
  } as unknown as AppContainer
  render(
    <ContainerProvider container={container}>
      <SelectionRulesPanel />
    </ContainerProvider>,
  )
  return { repo, router }
}

describe('Selection Rules', () => {
  it('creates a rule on a Preset, then starts its Backtest and opens it', async () => {
    const { repo, router } = renderPanel()
    await screen.findByText('No Selection Rules yet.')

    fireEvent.click(screen.getByRole('button', { name: 'New rule' }))
    const form = screen.getByRole('form', { name: 'New Selection Rule' })
    fireEvent.change(within(form).getByLabelText('Name'), { target: { value: 'Oversold five' } })
    fireEvent.change(within(form).getByLabelText('Radar Preset'), { target: { value: '2' } })
    fireEvent.change(within(form).getByLabelText('Hold top N'), { target: { value: '5' } })
    fireEvent.change(within(form).getByLabelText('Rebalance every (sessions)'), { target: { value: '10' } })
    fireEvent.click(within(form).getByRole('button', { name: 'Create' }))

    const row = (await screen.findByText('Oversold five')).closest('tr') as HTMLElement
    expect(within(row).getByText('Oversold')).toBeTruthy()
    expect(within(row).getByText('top 5')).toBeTruthy()
    expect(within(row).getByText('10 sessions')).toBeTruthy()
    expect(repo.rules[0]).toMatchObject({ presetId: 2, topN: 5, rebalanceSessions: 10 })

    fireEvent.click(within(row).getByRole('button', { name: 'Backtest' }))
    const backtest = screen.getByRole('form', { name: 'Backtest Oversold five' })
    fireEvent.change(within(backtest).getByLabelText('Start date'), { target: { value: '2019-06-03' } })
    fireEvent.change(within(backtest).getByLabelText('Currency'), { target: { value: 'usd' } })
    fireEvent.click(within(backtest).getByRole('button', { name: 'Start Backtest' }))

    await waitFor(() => expect(repo.backtests).toHaveLength(1))
    expect(repo.backtests[0]).toEqual({
      ruleId: repo.rules[0].id,
      input: { startDate: '2019-06-03', horizonMonths: 6, currency: 'USD', capital: 10000, fee: 0.001 },
    })
    await waitFor(() => expect(router.path$.get()).toBe('/portfolio/simulations/101'))
  })

  it("shows what stops a rule and doesn't let it run", async () => {
    renderPanel([
      {
        id: 3,
        name: 'Broken',
        presetId: null,
        presetName: null,
        topN: 2,
        rebalanceSessions: 5,
        problem: 'Its Radar Preset was deleted: pick another',
      },
    ])

    const row = (await screen.findByText('Broken')).closest('tr') as HTMLElement
    expect(within(row).getByText('Its Radar Preset was deleted: pick another')).toBeTruthy()
    expect(within(row).getByText('Deleted')).toBeTruthy()
    expect((within(row).getByRole('button', { name: 'Backtest' }) as HTMLButtonElement).disabled).toBe(true)
  })
})
