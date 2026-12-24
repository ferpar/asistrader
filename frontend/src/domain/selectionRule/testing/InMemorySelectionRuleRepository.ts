import type { ISelectionRuleRepository } from '../ISelectionRuleRepository'
import type { BacktestInput, SelectionRule, SelectionRuleInput } from '../types'

/** Selection Rules in memory, for tests: `presets` names the Presets a rule may pick. */
export class InMemorySelectionRuleRepository implements ISelectionRuleRepository {
  rules: SelectionRule[] = []
  backtests: { ruleId: number; input: BacktestInput }[] = []
  /** Set to make the next call fail with this message. */
  failWith: string | null = null
  private nextId = 1

  constructor(private readonly presets: Record<number, string> = {}) {}

  private check(): void {
    if (this.failWith) {
      const message = this.failWith
      this.failWith = null
      throw new Error(message)
    }
  }

  private build(id: number, input: SelectionRuleInput): SelectionRule {
    return {
      id,
      name: input.name,
      presetId: input.presetId,
      presetName: this.presets[input.presetId] ?? null,
      topN: input.topN,
      rebalanceSessions: input.rebalanceSessions,
      problem: null,
    }
  }

  async fetchRules(): Promise<SelectionRule[]> {
    this.check()
    return [...this.rules].sort((a, b) => a.name.localeCompare(b.name))
  }

  async createRule(input: SelectionRuleInput): Promise<SelectionRule> {
    this.check()
    const rule = this.build(this.nextId++, input)
    this.rules.push(rule)
    return rule
  }

  async updateRule(id: number, input: SelectionRuleInput): Promise<SelectionRule> {
    this.check()
    const rule = this.build(id, input)
    this.rules = this.rules.map((r) => (r.id === id ? rule : r))
    return rule
  }

  async deleteRule(id: number): Promise<void> {
    this.check()
    this.rules = this.rules.filter((r) => r.id !== id)
  }

  async startBacktest(ruleId: number, input: BacktestInput): Promise<number> {
    this.check()
    this.backtests.push({ ruleId, input })
    return 100 + this.backtests.length
  }
}
