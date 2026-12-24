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

/** How often a Simulation whose Reveal isn't stored yet is read again. */
export const REVEAL_POLL_MS = 5000

/** Reached its Horizon, its Reveal not stored yet. */
const awaitingReveal = (review: SimulationReview) =>
  review.simulation.status === 'revealing' || review.reveal?.status === 'pending'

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
 * The Simulations tab: every Simulation across the user's Players with the
 * Training Record, and one Simulation's review. Each load starts afresh; a
 * response from an older load is dropped. A review awaiting its Reveal
 * (`revealing`, or the Reveal `pending`) is read again every
 * `revealPollMs` until it is stored (reads never compute).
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
  private revealTimer: ReturnType<typeof setTimeout> | null = null

  constructor(
    private readonly repo: ISimulationRepository,
    private readonly revealPollMs = REVEAL_POLL_MS,
  ) {}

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
    this.stopReviewPolling()
    const generation = this.reviewGeneration
    this.review$.set(null)
    this.reviewError$.set(null)
    this.reviewLoading$.set(true)
    try {
      await this.readReview(id, generation)
    } catch (err) {
      if (generation === this.reviewGeneration) this.reviewError$.set(errorMessage(err, 'Failed to load the Simulation'))
    } finally {
      if (generation === this.reviewGeneration) this.reviewLoading$.set(false)
    }
  }

  /** Stop reading a review again (leaving its page); a response still on its way is dropped. */
  stopReviewPolling(): void {
    this.reviewGeneration++
    if (this.revealTimer !== null) clearTimeout(this.revealTimer)
    this.revealTimer = null
  }

  private async readReview(id: number, generation: number): Promise<void> {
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
    const review: SimulationReview = {
      simulation,
      portfolio: value(portfolio, 'Failed to load the Simulated Portfolio'),
      transactions: value(transactions, 'Failed to load the Transactions'),
      performance: value(performance, 'Failed to load the Performance Index'),
      reveal: value(reveal, 'Failed to load the Reveal'),
      errors,
    }
    this.review$.set(review)
    if (awaitingReveal(review)) this.scheduleReveal(id, generation)
  }

  /** Read the review again later, in place (no loading state), while its Reveal is awaited. */
  private scheduleReveal(id: number, generation: number): void {
    this.revealTimer = setTimeout(() => {
      this.revealTimer = null
      if (generation !== this.reviewGeneration) return
      this.readReview(id, generation).catch(() => {
        if (generation === this.reviewGeneration) this.scheduleReveal(id, generation)
      })
    }, this.revealPollMs)
  }
}
