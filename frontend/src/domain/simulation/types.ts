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
 * money in the Simulation's currency.
 */

export type SimulationMode = 'blind' | 'named'
export type SimulationStatus = 'active' | 'revealing' | 'revealed' | 'reveal_failed'
export type BaselineKind = 'benchmark' | 'equal_weight_universe' | 'top_vigor'
/** The Benchmark is a price index, so it is a price return; everything else total return. */
export type ReturnMeasure = 'price_return' | 'total_return'

export const BASELINE_KINDS: readonly BaselineKind[] = ['benchmark', 'equal_weight_universe', 'top_vigor']

export const BASELINE_LABELS: Record<BaselineKind, string> = {
  benchmark: 'Benchmark',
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

/** Who plays: the user (`apiKeyId` null) or one of their agents, by its key's name. */
export interface SimulationPlayer {
  apiKeyId: number | null
  name: string | null
}

/** A Player as the record names it: "You", or the key's name. */
export function playerLabel(player: { name: string | null }): string {
  return player.name ?? 'You'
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
  capital: number
  fee: number
  sessionsElapsed: number
  /** Null when Blind. */
  startDate: string | null
  simulationDate: string | null
  horizonDate: string | null
  /** Its scores once revealed; null before, and when the Reveal failed. */
  reveal: RevealSummary | null
}

/** A Holding on the Simulation Date: an alias, a rebased price and units on that basis when Blind. */
export interface SimulationHolding {
  instrument: string
  symbol: string | null
  name: string | null
  units: number | null
  price: number | null
  cost: number
  value: number
  weight: number | null
  unrealizedGain: number
  unrealizedGainPct: number | null
}

export interface SimulatedPortfolio {
  sessionsElapsed: number
  date: string | null
  currency: string
  capital: number
  cash: number
  totalValue: number
  totalReturnPct: number
  performanceIndex: number
  holdings: SimulationHolding[]
}

export type SimulationTransactionKind = 'buy' | 'sell' | 'deposit' | 'withdrawal'

/** A Transaction of the Simulated Portfolio, a Buy or Sell with its Rationale. */
export interface SimulationTransaction {
  id: number
  kind: SimulationTransactionKind
  session: number
  date: string | null
  instrument: string | null
  units: number | null
  price: number | null
  fees: number | null
  amount: number
  rationale: string | null
}

export interface PerformancePoint {
  session: number
  date: string | null
  performanceIndex: number
  totalValue: number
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

export interface RevealReady {
  status: 'ready'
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

export interface TrainingRecordHorizon {
  horizonMonths: number
  reveals: number
  failed: number
  averageTotalReturn: number | null
  baselines: TrainingRecordBaseline[]
  simulations: TrainingRecordEntry[]
}

export interface TrainingRecordPlayer {
  player: SimulationPlayer & { revoked: boolean }
  horizons: TrainingRecordHorizon[]
}

/** Per Player (the user, then each key, revoked ones marked), grouped by Horizon. */
export interface TrainingRecord {
  players: TrainingRecordPlayer[]
}
