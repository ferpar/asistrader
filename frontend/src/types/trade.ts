export type TradeStatus = 'plan' | 'ordered' | 'open' | 'close' | 'canceled'
/** `split`: paid out by a Split that left no whole unit (ADR 0009). */
export type ExitType = 'sl' | 'tp' | 'split'
export type CancelReason = 'input_error' | 'market_conditions' | 'ticker_fundamentals' | 'other'
export type OrderType = 'limit' | 'stop' | 'market'
export type TimeInEffect = 'day' | 'gtc' | 'gtd'
export type ExtendedFilter = 'all' | 'plan' | 'ordered' | 'open' | 'winning' | 'losing' | 'close' | 'canceled' | 'winners' | 'losers'
export type ExitLevelType = 'sl' | 'tp'
export type ExitLevelStatus = 'pending' | 'hit' | 'cancelled'


export interface ExitLevel {
  id: number
  trade_id: number
  level_type: ExitLevelType
  price: number
  units_pct: number // 0.0-1.0
  order_index: number
  status: ExitLevelStatus
  hit_date: string | null
  units_closed: number | null
  move_sl_to_breakeven: boolean
}

export interface ExitLevelCreateRequest {
  level_type: ExitLevelType
  price: number
  units_pct: number
  move_sl_to_breakeven?: boolean
}

export interface Trade {
  id: number
  number: number | null
  ticker: string
  ticker_name: string | null
  ticker_currency: string | null
  ticker_price_hint: number | null
  status: TradeStatus
  amount: number
  units: number
  entry_price: number
  stop_loss: number
  take_profit: number
  date_planned: string
  date_ordered: string | null
  date_actual: string | null
  exit_date: string | null
  exit_type: ExitType | null
  exit_price: number | null
  // Order details
  order_type: OrderType | null
  time_in_effect: TimeInEffect | null
  gtd_date: string | null
  auto_detect: boolean
  // Layered SL/TP
  is_layered: boolean
  remaining_units: number | null
  exit_levels: ExitLevel[]
  // Strategy
  strategy_id: number | null
  strategy_name: string | null
  followed_faithfully: boolean | null
  strategy_snapshot: Record<string, unknown> | null
  // Cancellation
  cancel_reason: CancelReason | null
  // Calculated fields
  risk_abs: number
  profit_abs: number
  risk_pct: number
  profit_pct: number
  ratio: number
}

export interface TradeListResponse {
  trades: Trade[]
  count: number
}

export interface TradeCreateRequest {
  ticker: string
  entry_price: number
  stop_loss?: number | null  // Optional: creates simple exit_level if no exit_levels
  take_profit?: number | null  // Optional: creates simple exit_level if no exit_levels
  units: number
  date_planned: string
  strategy_id?: number | null
  auto_detect?: boolean
  exit_levels?: ExitLevelCreateRequest[] | null
  order_type?: OrderType | null
  time_in_effect?: TimeInEffect | null
  gtd_date?: string | null
  // Set when the trade was drafted by an automated strategy.
  followed_faithfully?: boolean | null
  strategy_snapshot?: Record<string, unknown> | null
}

export interface TradeUpdateRequest {
  entry_price?: number
  units?: number
  status?: TradeStatus
  date_actual?: string
  exit_date?: string
  exit_price?: number
  exit_type?: ExitType
  strategy_id?: number | null
  exit_levels?: ExitLevelCreateRequest[] | null
  cancel_reason?: CancelReason
  order_type?: OrderType | null
  time_in_effect?: TimeInEffect | null
  gtd_date?: string | null
}

export interface TradeResponse {
  trade: Trade
  message: string
}

export interface PriceData {
  price: number | null
  currency: string | null
  valid: boolean
  /** When the Quote was taken (ISO 8601, UTC). Null/absent when unpriced or unknown. */
  as_of?: string | null
}

export interface BatchPriceRequest {
  symbols: string[]
}

export interface BatchPriceResponse {
  prices: Record<string, PriceData>
}

export interface LiveMetrics {
  currentPrice: number | null
  distanceToSL: number | null   // percentage
  distanceToTP: number | null   // percentage
  distanceToPE: number | null   // percentage from entry price
  unrealizedPnL: number | null  // absolute
  unrealizedPnLPct: number | null
}

export type TradeDirection = 'long' | 'short'

export interface ValidationError {
  field: string
  message: string
}

export interface ValidationResult {
  isValid: boolean
  errors: ValidationError[]
  direction: TradeDirection | null
}

// Trade Detection types
export type SLTPHitType = 'sl' | 'tp' | 'both'
export type EntryHitType = 'entry'

export type HitKind = 'intraday' | 'gap' | 'gap_on_entry' | 'unverifiable'

export interface SLTPAlert {
  trade_id: number
  ticker: string
  hit_type: SLTPHitType
  hit_date: string
  hit_price: number
  auto_detect: boolean
  auto_closed: boolean
  currency: string | null
  price_hint: number | null
  alert_kind: string
  level_key: string
  dismissed: boolean
  hit_kind: HitKind
  bar_open: number | null
  prev_close: number | null
  also_would_have_hit: string[]
}

export interface EntryAlert {
  trade_id: number
  ticker: string
  hit_type: EntryHitType
  hit_date: string
  entry_price: number
  auto_detect: boolean
  auto_opened: boolean
  currency: string | null
  price_hint: number | null
  alert_kind: string
  level_key: string
  dismissed: boolean
  hit_kind: HitKind
  bar_open: number | null
  prev_close: number | null
}

export interface LayeredAlert {
  trade_id: number
  ticker: string
  level_type: ExitLevelType
  level_index: number
  hit_date: string
  hit_price: number
  units_closed: number
  remaining_units: number
  auto_detect: boolean
  auto_processed: boolean
  currency: string | null
  price_hint: number | null
  alert_kind: string
  level_key: string
  dismissed: boolean
  hit_kind: HitKind
  bar_open: number | null
  prev_close: number | null
  also_would_have_hit: string[]
}

export interface SplitAlertLevel {
  level_type: ExitLevelType
  order_index: number
  price_before: number
  price_after: number
}

/** A Split Adjustment's notice (ADR 0009). `hit_date` is the Split's date. */
export interface SplitAlert {
  trade_id: number
  ticker: string
  hit_date: string
  ratio: number
  spin_off: boolean
  outcome: SplitOutcome
  units_before: number | null
  units_after: number | null
  entry_before: number | null
  entry_after: number | null
  levels: SplitAlertLevel[]
  cash_units: number | null
  cash_price: number | null
  exit_price: number | null
  currency: string | null
  price_hint: number | null
  alert_kind: string
  level_key: string
  dismissed: boolean
}

export type SplitOutcome = 'adjusted' | 'already_new' | 'closed' | 'canceled'

/** Identifies an alert for the dismissal blacklist. */
export interface AlertDismissRequest {
  trade_id: number
  hit_date: string
  alert_kind: string
  level_key: string
}

export interface TradeDetectionResponse {
  entry_alerts: EntryAlert[]
  sltp_alerts: SLTPAlert[]
  layered_alerts: LayeredAlert[]
  split_alerts?: SplitAlert[]
  split_adjusted_count?: number
  auto_opened_count: number
  auto_closed_count: number
  partial_close_count: number
  conflict_count: number
}

export interface MarkLevelHitRequest {
  hit_date: string
  hit_price?: number
}

// DTO aliases — existing types ARE the DTOs
export type TradeDTO = Trade
export type ExitLevelDTO = ExitLevel
export type PriceDataDTO = PriceData
export type EntryAlertDTO = EntryAlert
export type SLTPAlertDTO = SLTPAlert
export type LayeredAlertDTO = LayeredAlert
export type SplitAlertDTO = SplitAlert
export type TradeDetectionResponseDTO = TradeDetectionResponse

// Detection trace DTOs (snake_case wire format from the backend)

export interface LevelCheckDTO {
  key: string
  kind: 'sl' | 'tp' | 'entry'
  side: 'long' | 'short'
  price: number
  threshold: number
  pierced: boolean
  gap: boolean
}

export interface BarEvalDTO {
  date: string
  open: number | null
  high: number | null
  low: number | null
  close: number | null
  prev_close: number | null
  checks: LevelCheckDTO[]
  decision: 'skip' | 'no_data' | 'hit' | 'both_hit'
  chosen_keys: string[]
  reason: string
}

export interface ScanTraceDTO {
  kind: 'sltp' | 'entry' | 'layered' | 'none'
  trade_id: number | null
  side: 'long' | 'short'
  margin: number
  scan_from: string | null
  scan_to: string | null
  bars_scanned: number
  bars: BarEvalDTO[]
  verdict: string
  extras: Record<string, unknown>
}

export interface DetectionTraceResponseDTO {
  trace: ScanTraceDTO
  detector_kind: 'sltp' | 'entry' | 'layered' | 'none'
  what_if: Record<string, unknown>
}
