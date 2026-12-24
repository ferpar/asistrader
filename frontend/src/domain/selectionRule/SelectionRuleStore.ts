import { observable } from '@legendapp/state'
import type { IRadarPresetRepository } from '../radar/IRadarPresetRepository'
import type { ISelectionRuleRepository } from './ISelectionRuleRepository'
import type { BacktestInput, SelectionRule, SelectionRuleInput } from './types'

const errorMessage = (err: unknown, fallback: string) => (err instanceof Error ? err.message : fallback)

export interface PresetChoice {
  id: number
  name: string
}

/**
 * The user's Selection Rules and the Radar Presets they may pick, for the
 * Simulations tab: create, edit and delete rules, and start a rule's
 * Backtest (which runs on the server's worker; the tab then reviews it as a
 * Simulation).
 */
export class SelectionRuleStore {
  rules$ = observable<SelectionRule[]>([])
  presets$ = observable<PresetChoice[]>([])
  loading$ = observable(false)
  error$ = observable<string | null>(null)
  saving$ = observable(false)
  saveError$ = observable<string | null>(null)
  starting$ = observable(false)
  backtestError$ = observable<string | null>(null)

  private generation = 0

  constructor(
    private readonly repo: ISelectionRuleRepository,
    private readonly presetRepo: IRadarPresetRepository,
  ) {}

  async load(): Promise<void> {
    const generation = ++this.generation
    this.error$.set(null)
    this.loading$.set(true)
    try {
      const [rules, presets] = await Promise.all([this.repo.fetchRules(), this.presetRepo.fetchPresets()])
      if (generation !== this.generation) return
      this.rules$.set(rules)
      this.presets$.set(presets.map((p) => ({ id: p.id, name: p.name })))
    } catch (err) {
      if (generation === this.generation) this.error$.set(errorMessage(err, 'Failed to load Selection Rules'))
    } finally {
      if (generation === this.generation) this.loading$.set(false)
    }
  }

  /** Create a rule, or overwrite rule `id`; true when saved. */
  async save(input: SelectionRuleInput, id: number | null = null): Promise<boolean> {
    this.saving$.set(true)
    this.saveError$.set(null)
    try {
      const rule = id === null ? await this.repo.createRule(input) : await this.repo.updateRule(id, input)
      const others = this.rules$.peek().filter((r) => r.id !== rule.id)
      this.rules$.set([...others, rule].sort((a, b) => a.name.localeCompare(b.name)))
      return true
    } catch (err) {
      this.saveError$.set(errorMessage(err, 'Failed to save the Selection Rule'))
      return false
    } finally {
      this.saving$.set(false)
    }
  }

  async remove(id: number): Promise<void> {
    this.saveError$.set(null)
    try {
      await this.repo.deleteRule(id)
      this.rules$.set(this.rules$.peek().filter((r) => r.id !== id))
    } catch (err) {
      this.saveError$.set(errorMessage(err, 'Failed to delete the Selection Rule'))
    }
  }

  /** Start a Backtest of rule `ruleId`; its Simulation id, or null when refused. */
  async startBacktest(ruleId: number, input: BacktestInput): Promise<number | null> {
    this.starting$.set(true)
    this.backtestError$.set(null)
    try {
      return await this.repo.startBacktest(ruleId, input)
    } catch (err) {
      this.backtestError$.set(errorMessage(err, 'Failed to start the Backtest'))
      return null
    } finally {
      this.starting$.set(false)
    }
  }
}
