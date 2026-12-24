import type { ISelectionRuleRepository } from './ISelectionRuleRepository'
import type { BacktestInput, SelectionRule, SelectionRuleInput } from './types'
import type { BacktestStartResponse, SelectionRuleDTO, SelectionRuleListResponse } from '../../types/selectionRule'
import { buildHeaders, failure } from '../shared/httpHelpers'
import { mapSelectionRule, toBacktestStartRequest, toSelectionRuleRequest } from './mappers'

export class HttpSelectionRuleRepository implements ISelectionRuleRepository {
  constructor(
    private readonly baseUrl: string,
    private readonly getToken: () => string | null,
  ) {}

  private url(path = ''): string {
    return `${this.baseUrl}/api/selection-rules${path}`
  }

  async fetchRules(): Promise<SelectionRule[]> {
    const response = await fetch(this.url(), { headers: buildHeaders(this.getToken) })
    if (!response.ok) throw await failure(response, 'Failed to fetch Selection Rules')
    const data: SelectionRuleListResponse = await response.json()
    return data.rules.map(mapSelectionRule)
  }

  async createRule(input: SelectionRuleInput): Promise<SelectionRule> {
    const response = await fetch(this.url(), {
      method: 'POST',
      headers: buildHeaders(this.getToken, true),
      body: JSON.stringify(toSelectionRuleRequest(input)),
    })
    if (!response.ok) throw await failure(response, 'Failed to save the Selection Rule')
    const data: SelectionRuleDTO = await response.json()
    return mapSelectionRule(data)
  }

  async updateRule(id: number, input: SelectionRuleInput): Promise<SelectionRule> {
    const response = await fetch(this.url(`/${id}`), {
      method: 'PUT',
      headers: buildHeaders(this.getToken, true),
      body: JSON.stringify(toSelectionRuleRequest(input)),
    })
    if (!response.ok) throw await failure(response, 'Failed to save the Selection Rule')
    const data: SelectionRuleDTO = await response.json()
    return mapSelectionRule(data)
  }

  async deleteRule(id: number): Promise<void> {
    const response = await fetch(this.url(`/${id}`), { method: 'DELETE', headers: buildHeaders(this.getToken) })
    if (!response.ok) throw await failure(response, 'Failed to delete the Selection Rule')
  }

  async startBacktest(ruleId: number, input: BacktestInput): Promise<number> {
    const response = await fetch(this.url(`/${ruleId}/backtests`), {
      method: 'POST',
      headers: buildHeaders(this.getToken, true),
      body: JSON.stringify(toBacktestStartRequest(input)),
    })
    if (!response.ok) throw await failure(response, 'Failed to start the Backtest')
    const data: BacktestStartResponse = await response.json()
    return data.id
  }
}
