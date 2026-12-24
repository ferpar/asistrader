import { describe, expect, it } from 'vitest'
import { Decimal } from '../../shared/Decimal'
import { SelectionRuleStore } from '../SelectionRuleStore'
import { InMemorySelectionRuleRepository } from '../testing/InMemorySelectionRuleRepository'
import type { IRadarPresetRepository } from '../../radar/IRadarPresetRepository'
import type { RadarPreset } from '../../radar/types'

function presetRepo(presets: { id: number; name: string }[]): IRadarPresetRepository {
  return {
    fetchPresets: async () => presets.map((p) => ({ ...p, config: {}, createdAt: '', updatedAt: '' }) as RadarPreset),
    createPreset: async () => {
      throw new Error('unused')
    },
    updatePreset: async () => {
      throw new Error('unused')
    },
    deletePreset: async () => {},
  }
}

function setup() {
  const repo = new InMemorySelectionRuleRepository({ 1: 'Rising', 2: 'Oversold' })
  const store = new SelectionRuleStore(repo, presetRepo([{ id: 1, name: 'Rising' }, { id: 2, name: 'Oversold' }]))
  return { repo, store }
}

const INPUT = { name: 'Steepest two', presetId: 1, topN: 2, rebalanceSessions: 5 }

describe('SelectionRuleStore', () => {
  it('loads the rules and the Presets to pick from', async () => {
    const { repo, store } = setup()
    await repo.createRule(INPUT)

    await store.load()

    expect(store.rules$.get().map((r) => r.name)).toEqual(['Steepest two'])
    expect(store.presets$.get()).toEqual([
      { id: 1, name: 'Rising' },
      { id: 2, name: 'Oversold' },
    ])
  })

  it('creates, edits and deletes a rule', async () => {
    const { store } = setup()
    await store.load()

    expect(await store.save(INPUT)).toBe(true)
    const [rule] = store.rules$.get()
    expect(rule.presetName).toBe('Rising')

    expect(await store.save({ ...INPUT, presetId: 2, topN: 4 }, rule.id)).toBe(true)
    expect(store.rules$.get()).toHaveLength(1)
    expect(store.rules$.get()[0]).toMatchObject({ presetName: 'Oversold', topN: 4 })

    await store.remove(rule.id)
    expect(store.rules$.get()).toEqual([])
  })

  it("keeps the server's refusal to show", async () => {
    const { repo, store } = setup()
    repo.failWith = 'The Preset uses trade settings (ticker.activity)'

    expect(await store.save(INPUT)).toBe(false)
    expect(store.saveError$.get()).toBe('The Preset uses trade settings (ticker.activity)')
  })

  it("starts a Backtest and gives its Simulation's id", async () => {
    const { repo, store } = setup()
    const input = {
      startDate: '2019-06-03',
      horizonMonths: 3 as const,
      currency: 'USD',
      capital: Decimal.from('10000'),
      fee: Decimal.from('0.001'),
    }

    expect(await store.startBacktest(7, input)).toBe(101)
    expect(repo.backtests).toEqual([{ ruleId: 7, input }])

    repo.failWith = 'Its Radar Preset was deleted: pick another'
    expect(await store.startBacktest(7, input)).toBeNull()
    expect(store.backtestError$.get()).toBe('Its Radar Preset was deleted: pick another')
  })
})
