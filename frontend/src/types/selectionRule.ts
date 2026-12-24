import type { SimulationDTO } from './simulation'

export interface SelectionRuleDTO {
  id: number
  name: string
  preset_id: number | null
  preset_name: string | null
  top_n: number
  rebalance_sessions: number
  problem: string | null
  created_at: string
  updated_at: string
}

export interface SelectionRuleListResponse {
  rules: SelectionRuleDTO[]
}

export interface SelectionRuleRequest {
  name: string
  preset_id: number
  top_n: number
  rebalance_sessions: number
}

export interface BacktestStartRequest {
  start_date: string
  horizon_months: 3 | 6 | 12
  benchmark?: string | null
  currency?: string | null
  /** Decimal strings, sent exactly. */
  capital?: string | null
  fee?: string | null
}

export type BacktestStartResponse = SimulationDTO
