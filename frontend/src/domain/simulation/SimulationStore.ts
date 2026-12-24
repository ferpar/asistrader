import { observable } from '@legendapp/state'
import type { ISimulationRepository } from './ISimulationRepository'
import type {
  PerformancePoint,
  Reveal,
  SimulatedPortfolio,
  Simulation,
  SimulationTransaction,
  TrainingRecord,
} from './types'

const errorMessage = (err: unknown, fallback: string) => (err instanceof Error ? err.message : fallback)

/**
 * One Simulation under review: its settings, its Simulated Portfolio, its
 * Transactions and Performance Index (as its Player sees them), and its
 * Reveal once it reached its Horizon (null while it runs: an active
 * Simulation has none to read). A part that failed to load is null, with
 * its error in `errors`.
 */
export interface SimulationReview {
  simulation: Simulation
  portfolio: SimulatedPortfolio | null
  transactions: SimulationTransaction[] | null
  performance: PerformancePoint[] | null
  reveal: Reveal | null
  errors: string[]
}

/**
 * The Simulations tab (review only): every Simulation across the user's
 * Players with the Training Record, and one Simulation's review. Each load
 * starts afresh; a response from an older load is dropped.
 */
export class SimulationStore {
  simulations$ = observable<Simulation[]>([])
  trainingRecord$ = observable<TrainingRecord | null>(null)
  listLoading$ = observable(false)
  listError$ = observable<string | null>(null)
  recordError$ = observable<string | null>(null)

  review$ = observable<SimulationReview | null>(null)
  reviewLoading$ = observable(false)
  reviewError$ = observable<string | null>(null)

  private listGeneration = 0
  private reviewGeneration = 0

  constructor(private readonly repo: ISimulationRepository) {}

  /** The Simulations and the Training Record, side by side: one failing doesn't hide the other. */
  async loadList(): Promise<void> {
    const generation = ++this.listGeneration
    this.listLoading$.set(true)
    this.listError$.set(null)
    this.recordError$.set(null)
    const [simulations, record] = await Promise.allSettled([
      this.repo.fetchSimulations(),
      this.repo.fetchTrainingRecord(),
    ])
    if (generation !== this.listGeneration) return
    if (simulations.status === 'fulfilled') this.simulations$.set(simulations.value)
    else this.listError$.set(errorMessage(simulations.reason, 'Failed to load Simulations'))
    if (record.status === 'fulfilled') this.trainingRecord$.set(record.value)
    else this.recordError$.set(errorMessage(record.reason, 'Failed to load the Training Record'))
    this.listLoading$.set(false)
  }

  /** One Simulation's review: its parts read side by side; its Reveal only once it reached its Horizon. */
  async loadReview(id: number): Promise<void> {
    const generation = ++this.reviewGeneration
    this.review$.set(null)
    this.reviewError$.set(null)
    this.reviewLoading$.set(true)
    try {
      const simulation = await this.repo.fetchSimulation(id)
      if (generation !== this.reviewGeneration) return
      const [portfolio, transactions, performance, reveal] = await Promise.allSettled([
        this.repo.fetchPortfolio(id),
        this.repo.fetchTransactions(id),
        this.repo.fetchPerformance(id),
        simulation.status === 'active' ? Promise.resolve(null) : this.repo.fetchReveal(id),
      ])
      if (generation !== this.reviewGeneration) return
      const errors: string[] = []
      const value = <T>(result: PromiseSettledResult<T>, fallback: string): T | null => {
        if (result.status === 'fulfilled') return result.value
        errors.push(errorMessage(result.reason, fallback))
        return null
      }
      this.review$.set({
        simulation,
        portfolio: value(portfolio, 'Failed to load the Simulated Portfolio'),
        transactions: value(transactions, 'Failed to load the Transactions'),
        performance: value(performance, 'Failed to load the Performance Index'),
        reveal: value(reveal, 'Failed to load the Reveal'),
        errors,
      })
    } catch (err) {
      if (generation === this.reviewGeneration) this.reviewError$.set(errorMessage(err, 'Failed to load the Simulation'))
    } finally {
      if (generation === this.reviewGeneration) this.reviewLoading$.set(false)
    }
  }
}
