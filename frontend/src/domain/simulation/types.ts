import type { Decimal } from '../shared/Decimal'

/**
 * Simulations under review (GLOSSARY.md, ADR 0011): read through the
 * Simulation endpoints only, never the Portfolio ones (a Simulated Portfolio
 * isn't a Portfolio of the user's).
 *
 * While a Simulation runs, everything here is exactly what its Player sees:
 * a Blind one's instruments are aliases ("Instrument 17"), its prices are
 * rebased, and its days are counts of Benchmark sessions since the start
 * (`session`), with no dates. Only its Reveal, once revealed, discloses what
 * those stood for (`disclosure.ts`).
 *
 * Dates are ISO strings (`YYYY-MM-DD`), returns fractions (0.05 = 5%), and
 * money (Decimal) in the Simulation's currency.
 */

export type SimulationMode = 'blind' | 'named'
export type SimulationStatus = 'active' | 'revealing' | 'revealed' | 'reveal_failed'
export type BaselineKind = 'benchmark' | 'equal_weight_universe' | 'top_vigor'
/** The Benchmark is a price index, so it is a price return; everything else total return. */
export type ReturnMeasure = 'price_return' | 'total_return'

export const BASELINE_KINDS: readonly BaselineKind[] = ['benchmark', 'equal_weight_universe', 'top_vigor']

export const BASELINE_LABELS: Record<BaselineKind, string> = {
  benchmark: 'Benchmark (price return)',
  equal_weight_universe: 'Equal-weight universe',
  top_vigor: 'Top N by Vigor',
}

export const STATUS_LABELS: Record<SimulationStatus, string> = {
  active: 'Running',
  revealing: 'Revealing',
  revealed: 'Revealed',
  reveal_failed: 'Reveal failed',
}

export const MODE_LABELS: Record<SimulationMode, string> = { blind: 'Blind', named: 'Named' }

export type PlayerKind = 'user' | 'agent' | 'selection_rule'

/**
 * Who plays (`kind`): the user, one of their agents (`apiKeyId`, by its key's
 * name) or, in a Backtest, one of their Selection Rules (`selectionRuleId`, by
 * the rule's name). `name` is null for the user.
 */
export interface SimulationPlayer {
  kind: PlayerKind
  apiKeyId: number | null
  selectionRuleId: number | null
  name: string | null
}

/** A Backtest's Selection Rule as it ran: its Preset's name, N and cadence (Benchmark sessions). */
export interface BacktestRule {
  presetName: string
  topN: number
  rebalanceSessions: number
}

/** A day as a Blind Simulation counts it: Benchmark sessions since the start (0). */
export const sessionLabel = (session: number) => `Session ${session}`

/** A Player as the record names it: "You", the key's name, or "Rule: " and the Selection Rule's name. */
export function playerLabel(player: SimulationPlayer): string {
  if (player.kind === 'user') return 'You'
  if (player.kind === 'selection_rule') return `Rule: ${player.name ?? ''}`
  return player.name ?? ''
}

/** A stable key for a Player in a list. */
export function playerKey(player: SimulationPlayer): string {
  if (player.kind === 'selection_rule') return `rule-${player.selectionRuleId}`
  if (player.kind === 'agent') return `key-${player.apiKeyId}`
  return 'you'
}

/** A revealed Simulation's score against one baseline; null when it didn't apply. */
export interface BaselineReturn {
  kind: BaselineKind
  measure: ReturnMeasure
  applicable: boolean
  totalReturn: number | null
  excessReturn: number | null
}

export interface RevealSummary {
  totalReturn: number
  baselines: BaselineReturn[]
}

export interface Simulation {
  id: number
  mode: SimulationMode
  status: SimulationStatus
  player: SimulationPlayer
  horizonMonths: number
  /** "Benchmark A" while a Blind Simulation hides it. */
  benchmark: string
  currency: string
  capital: Decimal
  /** A fraction of each fill (0.001 = 0.1%). */
  fee: number
  sessionsElapsed: number
  /** Null when Blind. */
  startDate: string | null
  simulationDate: string | null
  horizonDate: string | null
  /** Its scores once revealed; null before, and when the Reveal failed. */
  reveal: RevealSummary | null
  /** A Backtest's rule as it ran (its Player is the rule); null or absent for a Simulation. */
  backtest?: BacktestRule | null
}

/** A Holding on the Simulation Date: an alias, a rebased price and units on that basis when Blind. */
export interface SimulationHolding {
  instrument: string
  symbol: string | null
  name: string | null
  units: Decimal | null
  price: Decimal | null
  cost: Decimal
  value: Decimal
  weight: number | null
  unrealizedGain: Decimal
  unrealizedGainPct: number | null
}

export type OrderSide = 'buy' | 'sell'
export type OrderStatus = 'pending' | 'filled' | 'cancelled' | 'unfilled'

/**
 * A Player's Buy (`amount`) or Sell (`units` when Named, `fraction` of the
 * holding when Blind) placed on a session, with its Rationale; `note` says
 * why an unfilled one wasn't filled.
 */
export interface SimulationOrder {
  id: number
  side: OrderSide
  instrument: string
  amount: Decimal | null
  units: Decimal | null
  fraction: number | null
  rationale: string | null
  status: OrderStatus
  placedSession: number
  placedDate: string | null
  note: string | null
}

export interface SimulatedPortfolio {
  sessionsElapsed: number
  date: string | null
  currency: string
  capital: Decimal
  cash: Decimal
  /** The Cash pending Buys leave: what a new Buy may spend. */
  availableCash: Decimal
  totalValue: Decimal
  totalReturnPct: number
  performanceIndex: number
  holdings: SimulationHolding[]
  /** Placed on the Simulation Date, filled once the clock moves past it. */
  pendingOrders: SimulationOrder[]
}

export type SimulationTransactionKind = 'buy' | 'sell' | 'deposit' | 'withdrawal'

/** A Transaction of the Simulated Portfolio, a Buy or Sell with its Rationale. */
export interface SimulationTransaction {
  id: number
  kind: SimulationTransactionKind
  session: number
  date: string | null
  instrument: string | null
  units: Decimal | null
  price: Decimal | null
  fees: Decimal | null
  amount: Decimal
  rationale: string | null
}

export interface PerformancePoint {
  session: number
  date: string | null
  performanceIndex: number
  totalValue: Decimal
}

/** An instrument (or the Benchmark) a Reveal discloses: the alias it went by when Blind. */
export interface RevealInstrument {
  alias: string | null
  symbol: string
  name: string | null
}

export interface RevealScore {
  totalReturn: number
  /** 100 on the start date, one value per session. */
  index: number[]
}

export interface RevealBaseline {
  kind: BaselineKind
  measure: ReturnMeasure
  applicable: boolean
  score: RevealScore | null
  excessReturn: number | null
}

/** An order as the Reveal discloses it: the real instrument and dates, with its Rationale. */
export interface RevealOrder {
  id: number
  side: OrderSide
  status: OrderStatus
  instrument: RevealInstrument
  placedSession: number
  placedDate: string
  filledDate: string | null
  amount: Decimal | null
  units: Decimal | null
  price: Decimal | null
  total: Decimal | null
  rationale: string | null
  note: string | null
}

export interface RevealReady {
  status: 'ready'
  /** The Simulation's currency, which every figure is in. */
  currency: string
  statements: string[]
  methodVersion: number | null
  instrumentsBought: number | null
  startDate: string
  endDate: string
  benchmark: RevealInstrument
  /** Session counts from the start (0) and their dates. */
  sessions: { session: number; date: string }[]
  player: RevealScore
  baselines: RevealBaseline[]
  instruments: RevealInstrument[]
  orders: RevealOrder[]
}

/** A Simulation's Reveal: not stored yet, failed (with why), or its scores and disclosures. */
export type Reveal = { status: 'pending' } | { status: 'failed'; failure: string } | RevealReady

/** One finished Simulation in the Training Record. */
export interface TrainingRecordEntry {
  simulationId: number
  mode: SimulationMode
  status: 'revealed' | 'reveal_failed'
  totalReturn: number | null
  baselines: BaselineReturn[]
  failure: string | null
}

export interface TrainingRecordBaseline {
  kind: BaselineKind
  measure: ReturnMeasure
  /** The Reveals it applied to. */
  scored: number
  averageExcessReturn: number | null
  beaten: number
  beatRate: number | null
}

/** A Player's finished Simulations of one Horizon, scored by one method (never mixed). */
export interface TrainingRecordHorizon {
  horizonMonths: number
  methodVersion: number
  reveals: number
  failed: number
  averageTotalReturn: number | null
  baselines: TrainingRecordBaseline[]
  simulations: TrainingRecordEntry[]
}

export interface TrainingRecordPlayer {
  /** `revoked`: a revoked key; `deleted`: a deleted Selection Rule. */
  player: SimulationPlayer & { revoked: boolean; deleted: boolean }
  horizons: TrainingRecordHorizon[]
}

/** Per Player (the user, then each key, revoked ones marked, then each Selection Rule, deleted ones marked), grouped by Horizon. */
export interface TrainingRecord {
  players: TrainingRecordPlayer[]
}
