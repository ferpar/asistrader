import type { BacktestInput, SelectionRule, SelectionRuleInput } from './types'

export interface ISelectionRuleRepository {
  /** The user's Selection Rules, by name. */
  fetchRules(): Promise<SelectionRule[]>
  createRule(input: SelectionRuleInput): Promise<SelectionRule>
  updateRule(id: number, input: SelectionRuleInput): Promise<SelectionRule>
  /** Delete a rule; its Backtests stay, under its name. */
  deleteRule(id: number): Promise<void>
  /** Start a Backtest of a rule on the server's worker; resolves to its Simulation id. */
  startBacktest(ruleId: number, input: BacktestInput): Promise<number>
}
