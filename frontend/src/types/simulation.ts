/** The Simulation endpoints' DTOs (`/api/simulations`, backend `models/schemas.py`). */

export type SimulationModeDTO = 'blind' | 'named'
export type SimulationStatusDTO = 'active' | 'revealing' | 'revealed' | 'reveal_failed'
export type BaselineKindDTO = 'benchmark' | 'equal_weight_universe' | 'top_vigor'
export type MeasureDTO = 'price_return' | 'total_return'

export interface SimulationBaselineReturnDTO {
  kind: BaselineKindDTO
  measure: MeasureDTO
  applicable: boolean
  total_return: number | null
  excess_return: number | null
}

export interface SimulationRevealSummaryDTO {
  total_return: number
  baselines: SimulationBaselineReturnDTO[]
}

export interface SimulationDTO {
  id: number
  mode: SimulationModeDTO
  status: SimulationStatusDTO
  player: { api_key_id: number | null; name: string | null }
  horizon_months: number
  benchmark: string
  currency: string
  capital: number
  fee: number
  sessions_elapsed: number
  start_date: string | null
  simulation_date: string | null
  horizon_date: string | null
  radar: 'pending' | 'ready'
  reveal: SimulationRevealSummaryDTO | null
}

export interface SimulationListResponse {
  simulations: SimulationDTO[]
}

export interface SimulationHoldingDTO {
  instrument: string
  symbol: string | null
  name: string | null
  units: number | null
  price: number | null
  price_date: string | null
  cost: number
  value: number
  weight: number | null
  unrealized_gain: number
  unrealized_gain_pct: number | null
}

export interface SimulationFillDTO {
  session: number
  date: string | null
  units: number | null
  price: number | null
  fees: number
  total: number
}

export interface SimulationOrderDTO {
  id: number
  side: 'buy' | 'sell'
  instrument: string
  amount: number | null
  units: number | null
  fraction: number | null
  rationale: string | null
  status: 'pending' | 'filled' | 'cancelled' | 'unfilled'
  placed_session: number
  placed_date: string | null
  fill: SimulationFillDTO | null
  note: string | null
}

export interface SimulationPortfolioResponse {
  simulation_id: number
  sessions_elapsed: number
  date: string | null
  currency: string
  capital: number
  cash: number
  available_cash: number
  invested: number
  portfolio_value: number
  total_value: number
  total_return_pct: number
  unrealized_gain: number
  unrealized_gain_pct: number | null
  realized_gain: number
  total_gain: number
  performance_index: number
  holdings: SimulationHoldingDTO[]
  pending_orders: SimulationOrderDTO[]
}

export interface SimulationTransactionDTO {
  id: number
  kind: 'buy' | 'sell' | 'deposit' | 'withdrawal'
  session: number
  date: string | null
  instrument: string | null
  units: number | null
  price: number | null
  fees: number | null
  amount: number
  rationale: string | null
  order_id: number | null
}

export interface SimulationTransactionListResponse {
  transactions: SimulationTransactionDTO[]
}

export interface SimulationPerformanceResponse {
  simulation_id: number
  currency: string
  points: { session: number; date: string | null; performance_index: number; total_value: number }[]
}

export interface SimulationRevealInstrumentDTO {
  alias: string | null
  symbol: string
  name: string | null
}

export interface SimulationRevealScoreDTO {
  total_return: number
  index: number[]
}

export interface SimulationRevealBaselineDTO {
  kind: BaselineKindDTO
  measure: MeasureDTO
  applicable: boolean
  members: string[]
  filled: string[]
  score: SimulationRevealScoreDTO | null
  excess_return: number | null
}

export interface SimulationRevealResponse {
  simulation_id: number
  status: 'pending' | 'ready' | 'failed'
  failure: string | null
  mode: SimulationModeDTO
  scored_on: 'total_return'
  statements: string[]
  method_version: number | null
  instruments_bought: number | null
  currency: string
  capital: number
  fee: number
  start_date: string | null
  end_date: string | null
  benchmark: SimulationRevealInstrumentDTO | null
  sessions: { session: number; date: string }[]
  player: SimulationRevealScoreDTO | null
  baselines: SimulationRevealBaselineDTO[]
  instruments: SimulationRevealInstrumentDTO[]
  orders: SimulationRevealOrderDTO[]
}

export interface SimulationRevealOrderDTO {
  id: number
  side: 'buy' | 'sell'
  status: 'pending' | 'filled' | 'cancelled' | 'unfilled'
  instrument: SimulationRevealInstrumentDTO
  placed_session: number
  placed_date: string
  filled_date: string | null
  amount: number | null
  units: number | null
  price: number | null
  fees: number | null
  total: number | null
  rationale: string | null
  note: string | null
}

export interface TrainingRecordBaselineDTO {
  kind: BaselineKindDTO
  measure: MeasureDTO
  scored: number
  average_excess_return: number | null
  beaten: number
  beat_rate: number | null
}

export interface TrainingRecordSimulationDTO {
  simulation_id: number
  mode: SimulationModeDTO
  status: 'revealed' | 'reveal_failed'
  total_return: number | null
  baselines: SimulationBaselineReturnDTO[]
  failure: string | null
}

export interface TrainingRecordHorizonDTO {
  horizon_months: number
  method_version: number
  reveals: number
  failed: number
  average_total_return: number | null
  baselines: TrainingRecordBaselineDTO[]
  simulations: TrainingRecordSimulationDTO[]
}

export interface TrainingRecordResponse {
  players: {
    player: { api_key_id: number | null; name: string | null; revoked: boolean }
    horizons: TrainingRecordHorizonDTO[]
  }[]
}
