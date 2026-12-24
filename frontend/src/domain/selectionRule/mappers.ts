import type { BacktestStartRequest, SelectionRuleDTO, SelectionRuleRequest } from '../../types/selectionRule'
import type { BacktestInput, SelectionRule, SelectionRuleInput } from './types'

export function mapSelectionRule(dto: SelectionRuleDTO): SelectionRule {
  return {
    id: dto.id,
    name: dto.name,
    presetId: dto.preset_id,
    presetName: dto.preset_name,
    topN: dto.top_n,
    rebalanceSessions: dto.rebalance_sessions,
    problem: dto.problem,
  }
}

export function toSelectionRuleRequest(input: SelectionRuleInput): SelectionRuleRequest {
  return {
    name: input.name,
    preset_id: input.presetId,
    top_n: input.topN,
    rebalance_sessions: input.rebalanceSessions,
  }
}

export function toBacktestStartRequest(input: BacktestInput): BacktestStartRequest {
  return {
    start_date: input.startDate,
    horizon_months: input.horizonMonths,
    currency: input.currency,
    capital: input.capital.toFixed(),
    fee: input.fee.toFixed(),
  }
}
