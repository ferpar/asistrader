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

export interface SimulationPlayerDTO {
  kind: 'user' | 'agent' | 'selection_rule'
  api_key_id: number | null
  selection_rule_id: number | null
  name: string | null
}

export interface SimulationDTO {
  id: number
  mode: SimulationModeDTO
  status: SimulationStatusDTO
  player: SimulationPlayerDTO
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
  backtest?: { preset_name: string; top_n: number; rebalance_sessions: number } | null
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
    player: SimulationPlayerDTO & { revoked: boolean; deleted: boolean }
    horizons: TrainingRecordHorizonDTO[]
  }[]
}

// ── Playing a Simulation (#158) ──

export interface SimulationStartRequestDTO {
  mode: SimulationModeDTO
  horizon_months: 3 | 6 | 12
  benchmark?: string
  currency?: string
  capital?: number
  fee?: number
  /** Named only. */
  start_date?: string
}

export interface SimulationPivotDTO {
  /** Into the served RSI series; negative when before its start. */
  index: number
  rsi: number
  price: number | null
  /** Null when Blind. */
  date: string | null
  /** Sessions back from the card's last close (≤ 0). */
  session_offset: number
}

export interface SimulationDivergenceDTO {
  pivots: SimulationPivotDTO[]
  rsi_slope: number
  price_slope_pct: number
  touch_count: number
  strength: 'weak' | 'moderate' | 'strong'
}

export interface SimulationRegressionDTO {
  slope: number | null
  slope_pct: number | null
  annualized_tir: number | null
  r2: number | null
}

/** One window of Clean Momentum: its fitted trend, and how well the line fits. */
export interface SimulationCleanFitDTO {
  trend: number | null
  r2: number | null
}

/** An instrument's or the Benchmark's card on the Simulation Date, as the engine computed it. */
export interface SimulationCardDTO {
  /** The Symbol when Named, the alias when Blind ("Instrument 17", "Benchmark A"). */
  id: string
  symbol: string | null
  name: string | null
  market: string | null
  exchange: string | null
  last_close: { close: number | null; date: string | null; session_offset: number } | null
  sma: {
    sma5: number | null
    sma20: number | null
    sma50: number | null
    sma200: number | null
    structure: string | null
    bullish_score: number | null
  }
  sma_proportions: { key: 'P' | '5' | '20' | '50' | '200'; value: number | null; position: number }[]
  price_changes: {
    avg_change_50d: number | null
    avg_change_pct_50d: number | null
    avg_change_5d: number | null
    avg_change_pct_5d: number | null
  }
  linear_regression: { lr20: SimulationRegressionDTO; lr50: SimulationRegressionDTO; lr200: SimulationRegressionDTO }
  rsi: {
    series: (number | null)[]
    latest: number | null
    pivots: { highs: SimulationPivotDTO[]; lows: SimulationPivotDTO[] }
    divergence: { bearish: SimulationDivergenceDTO | null; bullish: SimulationDivergenceDTO | null }
  }
  momentum: { r1m: number | null; r3m: number | null; r6m: number | null; r1y: number | null; score: number | null } | null
  clean_momentum: {
    fit1m: SimulationCleanFitDTO
    fit3m: SimulationCleanFitDTO
    fit6m: SimulationCleanFitDTO
    fit1y: SimulationCleanFitDTO
    score: number | null
  } | null
  error: string | null
}

export interface SimulationRadarResponse {
  simulation_id: number
  status: 'pending' | 'ready'
  sessions_elapsed: number
  date: string | null
  instruments: SimulationCardDTO[]
  benchmark: SimulationCardDTO | null
}

export interface SimulationOrderRequestDTO {
  side: 'buy' | 'sell'
  instrument: string
  amount?: number
  units?: number
  fraction?: number
  rationale?: string
}

export type SimulationAdvanceRequestDTO = { sessions: number } | { to_horizon: true }
