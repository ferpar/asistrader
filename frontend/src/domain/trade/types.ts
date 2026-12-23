import { Decimal } from '../shared/Decimal'
import { TradeStatus, ExitType, ExitLevelType, ExitLevelStatus, SLTPHitType, EntryHitType, CancelReason, OrderType, TimeInEffect, HitKind, SplitOutcome } from '../../types/trade'

export type { HitKind }

export interface ExitLevel {
  id: number
  tradeId: number
  levelType: ExitLevelType
  price: Decimal
  unitsPct: Decimal
  orderIndex: number
  status: ExitLevelStatus
  hitDate: Date | null
  unitsClosed: number | null
  moveSlToBreakeven: boolean
}

export interface Trade {
  id: number
  number: number | null
  ticker: string
  tickerName: string | null
  tickerCurrency: string | null
  tickerPriceHint: number | null
  status: TradeStatus
  amount: Decimal
  units: number
  remainingUnits: number | null
  entryPrice: Decimal
  stopLoss: Decimal
  takeProfit: Decimal
  datePlanned: Date
  dateOrdered: Date | null
  dateActual: Date | null
  exitDate: Date | null
  exitType: ExitType | null
  exitPrice: Decimal | null
  orderType: OrderType | null
  timeInEffect: TimeInEffect | null
  gtdDate: Date | null
  autoDetect: boolean
  isLayered: boolean
  exitLevels: ExitLevel[]
  strategyId: number | null
  strategyName: string | null
  /** Whether auto-drafted prices were taken as-is (true) or nudged (false). Null for manual trades. */
  followedFaithfully: boolean | null
  /** Draft-time recommendation snapshot for realized-vs-expected analysis. Opaque blob. */
  strategySnapshot: Record<string, unknown> | null
  cancelReason: CancelReason | null
}

export interface TradeMetrics {
  riskAbs: Decimal
  profitAbs: Decimal
  riskPct: Decimal
  profitPct: Decimal
  ratio: Decimal
}

export type TradeWithMetrics = Trade & TradeMetrics

export interface PriceData {
  price: Decimal | null
  currency: string | null
  valid: boolean
  /** When the Quote was taken; null when unpriced or the source didn't say. */
  asOf: Date | null
}

export interface LiveMetrics {
  currentPrice: Decimal | null
  /** When the Quote `currentPrice` (and every figure here) is measured at was
   *  taken; null without a price or when its time is unknown. */
  quoteAsOf: Date | null
  distanceToSL: Decimal | null
  distanceToTP: Decimal | null
  distanceToPE: Decimal | null
  unrealizedPnL: Decimal | null
  unrealizedPnLPct: Decimal | null
}

/** The fields that identify an alert for the dismissal blacklist. */
export interface AlertSignature {
  tradeId: number
  hitDate: string
  alertKind: string
  levelKey: string
}

export interface EntryAlert {
  tradeId: number
  ticker: string
  hitType: EntryHitType
  hitDate: string
  entryPrice: Decimal
  autoDetect: boolean
  autoOpened: boolean
  currency: string | null
  priceHint: number | null
  alertKind: string
  levelKey: string
  dismissed: boolean
  hitKind: HitKind
  barOpen: Decimal | null
  prevClose: Decimal | null
}

export interface SLTPAlert {
  tradeId: number
  ticker: string
  hitType: SLTPHitType
  hitDate: string
  hitPrice: Decimal
  autoDetect: boolean
  autoClosed: boolean
  currency: string | null
  priceHint: number | null
  alertKind: string
  levelKey: string
  dismissed: boolean
  hitKind: HitKind
  barOpen: Decimal | null
  prevClose: Decimal | null
  alsoWouldHaveHit: string[]
}

export interface LayeredAlert {
  tradeId: number
  ticker: string
  levelType: ExitLevelType
  levelIndex: number
  hitDate: string
  hitPrice: Decimal
  unitsClosed: number
  remainingUnits: number
  autoDetect: boolean
  autoProcessed: boolean
  currency: string | null
  priceHint: number | null
  alertKind: string
  levelKey: string
  dismissed: boolean
  hitKind: HitKind
  barOpen: Decimal | null
  prevClose: Decimal | null
  alsoWouldHaveHit: string[]
}

export interface SplitAlertLevel {
  levelType: ExitLevelType
  orderIndex: number
  priceBefore: Decimal
  priceAfter: Decimal
}

/** A Split Adjustment's notice (ADR 0009): what a Split changed in a Trade.
 *  `hitDate` is the Split's date. */
export interface SplitAlert {
  tradeId: number
  ticker: string
  hitDate: string
  ratio: number
  spinOff: boolean
  outcome: SplitOutcome
  unitsBefore: number | null
  unitsAfter: number | null
  entryBefore: Decimal | null
  entryAfter: Decimal | null
  levels: SplitAlertLevel[]
  cashUnits: number | null
  cashPrice: Decimal | null
  exitPrice: Decimal | null
  currency: string | null
  priceHint: number | null
  alertKind: string
  levelKey: string
  dismissed: boolean
}

export interface DetectionResult {
  splitAdjustedCount: number
  autoOpenedCount: number
  autoClosedCount: number
  partialCloseCount: number
  conflictCount: number
}

/** Any alert kind — all share the dismissal-signature fields. */
export type AnyAlert = EntryAlert | SLTPAlert | LayeredAlert | SplitAlert

// --- Detection trace (mirrors backend ScanTrace / BarEval / LevelCheck) ---

export interface LevelCheck {
  key: string         // "sl" | "tp" | "entry" | "sl:1" | "tp:2" | ...
  kind: 'sl' | 'tp' | 'entry'
  side: 'long' | 'short'
  price: Decimal
  threshold: Decimal
  pierced: boolean
  gap: boolean
}

export interface BarEval {
  date: string        // ISO date
  open: Decimal | null
  high: Decimal | null
  low: Decimal | null
  close: Decimal | null
  prevClose: Decimal | null
  checks: LevelCheck[]
  decision: 'skip' | 'no_data' | 'hit' | 'both_hit'
  chosenKeys: string[]
  reason: string
}

export interface ScanTrace {
  kind: 'sltp' | 'entry' | 'layered' | 'none'
  tradeId: number | null
  side: 'long' | 'short'
  margin: Decimal
  scanFrom: string | null
  scanTo: string | null
  barsScanned: number
  bars: BarEval[]
  verdict: string
  extras: Record<string, unknown>
}

export interface DetectionTraceOverrides {
  sl?: number
  tp?: number
  entry?: number
  opened?: string    // YYYY-MM-DD
  planned?: string   // YYYY-MM-DD
  margin?: number
}

export interface DetectionTraceResult {
  trace: ScanTrace
  detectorKind: 'sltp' | 'entry' | 'layered' | 'none'
  whatIf: Record<string, unknown>
}
