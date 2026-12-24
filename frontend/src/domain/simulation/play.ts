import type { Simulation, SimulationMode } from './types'

/**
 * Playing a Simulation (#158): starting one, ordering on its Radar and
 * moving its clock, all through the Simulation endpoints. The server
 * referees (ADR 0011): it fills orders, moves the clock and refuses what the
 * rules don't allow; nothing here enforces them beyond shaping the requests.
 */

export const HORIZONS = [3, 6, 12] as const
export type HorizonMonths = (typeof HORIZONS)[number]

/** The fewest Benchmark sessions an advance moves, unless fewer are left to the Horizon. */
export const MIN_ADVANCE = 5

/** A new Simulation's settings, fixed from its start. Unset ones take the server's defaults. */
export interface SimulationSettings {
  mode: SimulationMode
  horizonMonths: HorizonMonths
  benchmark?: string | null
  currency?: string | null
  capital?: number | null
  /** A fraction of each fill (0.001 = 0.1%). */
  fee?: number | null
  /** Named only: a random one otherwise. */
  startDate?: string | null
}

/**
 * A Buy (an amount in the Simulation's currency, fee included) or a Sell:
 * units held when Named, a fraction of the holding (0 < f ≤ 1) when Blind.
 * `instrument` is a Radar card's id. The Rationale is optional for the user.
 */
export type OrderRequest =
  | { side: 'buy'; instrument: string; amount: number; rationale?: string | null }
  | { side: 'sell'; instrument: string; units: number; rationale?: string | null }
  | { side: 'sell'; instrument: string; fraction: number; rationale?: string | null }

/** How far to move the clock: a number of sessions, or every one left (a Blind Player can't count them). */
export type AdvanceStep = number | 'horizon'

/**
 * A Simulation the user plays here: theirs (not an agent's, nor a Backtest,
 * whose choices are its Selection Rule's) and still before its Horizon.
 */
export function isPlayable(simulation: Simulation): boolean {
  return simulation.status === 'active' && simulation.player.kind === 'user' && !simulation.backtest
}
