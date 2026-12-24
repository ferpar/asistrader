/**
 * Selection Rules and Backtests (GLOSSARY.md, #159). A Selection Rule is a
 * Radar Preset (with no trade settings: a Backtest can't apply those on a
 * past date), how many of its top instruments to hold, equally weighted, and
 * every how many Benchmark sessions to rebalance. A Backtest applies it from
 * a past start date to a Horizon on the server's worker, as a Simulation
 * whose Player is the rule; it is then reviewed like any Simulation.
 */

import type { Decimal } from '../shared/Decimal'

/** The bounds the server enforces (its own copy: `simulation/engine/selection.py`). */
export const MAX_TOP_N = 50
export const MIN_REBALANCE_SESSIONS = 5
export const MAX_REBALANCE_SESSIONS = 252

export interface SelectionRule {
  id: number
  name: string
  /** Null once its Preset was deleted. */
  presetId: number | null
  presetName: string | null
  topN: number
  rebalanceSessions: number
  /** What stops it running a Backtest now (its Preset deleted, or edited to filter on Trades); null when nothing. */
  problem: string | null
}

export interface SelectionRuleInput {
  name: string
  presetId: number
  topN: number
  rebalanceSessions: number
}

export type BacktestHorizon = 3 | 6 | 12

export interface BacktestInput {
  /** ISO date; the Backtest starts on the last Benchmark session on or before it. */
  startDate: string
  horizonMonths: BacktestHorizon
  /** Null for the user's default (their Portfolio currency, EUR without one). */
  currency: string | null
  capital: Decimal
  /** A fraction of each fill (0.001 = 0.1%). */
  fee: Decimal
}
