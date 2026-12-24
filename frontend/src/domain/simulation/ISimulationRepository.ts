import type {
  PerformancePoint,
  Reveal,
  SimulatedPortfolio,
  Simulation,
  SimulationTransaction,
  TrainingRecord,
} from './types'

/**
 * The Simulation endpoints, read-only (reviewing; playing is elsewhere). A
 * user reads their own Simulations and their agents'.
 */
export interface ISimulationRepository {
  /** Every Simulation across the user's Players, newest first. */
  fetchSimulations(): Promise<Simulation[]>
  fetchSimulation(id: number): Promise<Simulation>
  /** The Simulated Portfolio as of the Simulation Date, as its Player sees it. */
  fetchPortfolio(id: number): Promise<SimulatedPortfolio>
  /** Its Transactions, each Buy and Sell with its Rationale. */
  fetchTransactions(id: number): Promise<SimulationTransaction[]>
  /** Its Performance Index by session, up to the Simulation Date. */
  fetchPerformance(id: number): Promise<PerformancePoint[]>
  /** Its Reveal: only once it reached its Horizon (an active one has none). */
  fetchReveal(id: number): Promise<Reveal>
  fetchTrainingRecord(): Promise<TrainingRecord>
}
