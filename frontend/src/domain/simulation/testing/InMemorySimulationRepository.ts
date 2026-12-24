import type { ISimulationRepository } from '../ISimulationRepository'
import type {
  PerformancePoint,
  Reveal,
  SimulatedPortfolio,
  Simulation,
  SimulationTransaction,
  TrainingRecord,
} from '../types'

/** What the repository holds of one Simulation. */
export interface StoredSimulation {
  simulation: Simulation
  portfolio: SimulatedPortfolio
  transactions: SimulationTransaction[]
  performance: PerformancePoint[]
  /** Its Reveal; the API refuses one for an active Simulation (409), and so does this. */
  reveal?: Reveal
}

/**
 * The Simulation endpoints kept in memory, for tests. Counts the Reveals
 * read, so a test can tell none was asked for an active Simulation.
 */
export class InMemorySimulationRepository implements ISimulationRepository {
  simulations: StoredSimulation[] = []
  trainingRecord: TrainingRecord = { players: [] }
  revealReads = 0
  /** Makes the next call to that method fail with this message. */
  failing: Partial<Record<keyof ISimulationRepository, string>> = {}

  constructor(simulations: StoredSimulation[] = [], trainingRecord?: TrainingRecord) {
    this.simulations = simulations
    if (trainingRecord) this.trainingRecord = trainingRecord
  }

  private check(method: keyof ISimulationRepository): void {
    const message = this.failing[method]
    if (message === undefined) return
    delete this.failing[method]
    throw new Error(message)
  }

  private find(id: number): StoredSimulation {
    const found = this.simulations.find((s) => s.simulation.id === id)
    if (!found) throw new Error(`Simulation ${id} not found`)
    return found
  }

  async fetchSimulations(): Promise<Simulation[]> {
    this.check('fetchSimulations')
    return this.simulations.map((s) => s.simulation).sort((a, b) => b.id - a.id)
  }

  async fetchSimulation(id: number): Promise<Simulation> {
    this.check('fetchSimulation')
    return this.find(id).simulation
  }

  async fetchPortfolio(id: number): Promise<SimulatedPortfolio> {
    this.check('fetchPortfolio')
    return this.find(id).portfolio
  }

  async fetchTransactions(id: number): Promise<SimulationTransaction[]> {
    this.check('fetchTransactions')
    return this.find(id).transactions
  }

  async fetchPerformance(id: number): Promise<PerformancePoint[]> {
    this.check('fetchPerformance')
    return this.find(id).performance
  }

  async fetchReveal(id: number): Promise<Reveal> {
    this.check('fetchReveal')
    this.revealReads++
    const stored = this.find(id)
    if (stored.simulation.status === 'active') {
      throw new Error("The Simulation hasn't reached its Horizon: nothing is revealed yet")
    }
    return stored.reveal ?? { status: 'pending' }
  }

  async fetchTrainingRecord(): Promise<TrainingRecord> {
    this.check('fetchTrainingRecord')
    return this.trainingRecord
  }
}
