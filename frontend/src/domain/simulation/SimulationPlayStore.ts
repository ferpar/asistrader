import { observable } from '@legendapp/state'
import type { ISimulationPlayRepository } from './ISimulationPlayRepository'
import type { AdvanceStep, OrderRequest, SimulationSettings } from './play'
import type { SimulatedRadar } from './simulatedRadar'
import type { PerformancePoint, SimulatedPortfolio, Simulation, SimulationTransaction } from './types'

const errorMessage = (err: unknown, fallback: string) => (err instanceof Error ? err.message : fallback)

/** How often a pending Radar is read again. */
export const RADAR_POLL_MS = 3000

/**
 * Playing one Simulation (#158): its settings, the Simulation Date's Radar,
 * its Simulated Portfolio, Transactions and Performance Index, and the
 * Player's choices (orders, the clock). The server referees; a refused
 * choice leaves its reason in `actionError$`.
 *
 * A Radar not stored yet is `pending` (reads never compute), so it is read
 * again every `pollMs` until ready. Once the Simulation reaches its Horizon
 * (`revealing`) there is nothing left to play: its Reveal is the review's.
 *
 * Every read and choice belongs to the Simulation open when it began
 * (`generation`): once another is opened, or the store closed, whatever it
 * still receives is dropped, and it schedules no poll.
 */
export class SimulationPlayStore {
  simulation$ = observable<Simulation | null>(null)
  radar$ = observable<SimulatedRadar | null>(null)
  portfolio$ = observable<SimulatedPortfolio | null>(null)
  transactions$ = observable<SimulationTransaction[] | null>(null)
  performance$ = observable<PerformancePoint[] | null>(null)
  loading$ = observable(false)
  /** The Simulation couldn't be opened. */
  error$ = observable<string | null>(null)
  /** Why the last choice was refused, or a part couldn't be read. */
  actionError$ = observable<string | null>(null)
  busy$ = observable(false)
  startError$ = observable<string | null>(null)
  starting$ = observable(false)

  private generation = 0
  private pollTimer: ReturnType<typeof setTimeout> | null = null

  constructor(
    private readonly repo: ISimulationPlayRepository,
    private readonly pollMs = RADAR_POLL_MS,
  ) {}

  /** Start a Simulation; null (with `startError$`) when the server refuses it. */
  async start(settings: SimulationSettings): Promise<Simulation | null> {
    this.starting$.set(true)
    this.startError$.set(null)
    try {
      return await this.repo.startSimulation(settings)
    } catch (err) {
      this.startError$.set(errorMessage(err, 'Failed to start the Simulation'))
      return null
    } finally {
      this.starting$.set(false)
    }
  }

  /** Open a Simulation to play: its settings, Radar, Simulated Portfolio, Transactions and Performance Index. */
  async open(id: number): Promise<void> {
    this.close()
    const generation = this.generation
    this.simulation$.set(null)
    this.radar$.set(null)
    this.portfolio$.set(null)
    this.transactions$.set(null)
    this.performance$.set(null)
    this.error$.set(null)
    this.loading$.set(true)
    try {
      const simulation = await this.repo.fetchSimulation(id)
      if (!this.current(generation)) return
      this.simulation$.set(simulation)
      await this.refresh(simulation.id, generation)
    } catch (err) {
      if (this.current(generation)) this.error$.set(errorMessage(err, 'Failed to load the Simulation'))
    } finally {
      if (this.current(generation)) this.loading$.set(false)
    }
  }

  /** Stop playing: no more polling, no choice in progress, and anything still on its way is dropped. */
  close(): void {
    this.generation++
    this.stopPolling()
    this.busy$.set(false)
    this.actionError$.set(null)
    this.loading$.set(false)
  }

  async placeOrder(order: OrderRequest): Promise<boolean> {
    return this.act('Failed to place the order', async (id, generation) => {
      await this.repo.placeOrder(id, order)
      await this.reloadPortfolio(id, generation)
    })
  }

  async cancelOrder(orderId: number): Promise<boolean> {
    return this.act('Failed to cancel the order', async (id, generation) => {
      await this.repo.cancelOrder(id, orderId)
      await this.reloadPortfolio(id, generation)
    })
  }

  /** Move the clock; past it, the new date's reads (or, at the Horizon, nothing more to play). */
  async advance(step: AdvanceStep): Promise<boolean> {
    return this.act('Failed to advance the clock', async (id, generation) => {
      const moved = await this.repo.advance(id, step)
      if (!this.current(generation)) return
      this.simulation$.set(moved)
      if (moved.status !== 'active') {
        this.stopPolling()
        return
      }
      this.radar$.set(null)
      await this.refresh(id, generation)
    })
  }

  private current(generation: number): boolean {
    return generation === this.generation
  }

  private stopPolling(): void {
    if (this.pollTimer !== null) clearTimeout(this.pollTimer)
    this.pollTimer = null
  }

  /** Run a choice for the open Simulation; true when it went through (and it is still open). */
  private async act(
    fallback: string,
    action: (id: number, generation: number) => Promise<void>,
  ): Promise<boolean> {
    const simulation = this.simulation$.get()
    if (!simulation) return false
    const generation = this.generation
    this.busy$.set(true)
    this.actionError$.set(null)
    try {
      await action(simulation.id, generation)
      return this.current(generation)
    } catch (err) {
      if (this.current(generation)) this.actionError$.set(errorMessage(err, fallback))
      return false
    } finally {
      if (this.current(generation)) this.busy$.set(false)
    }
  }

  private async reloadPortfolio(id: number, generation: number): Promise<void> {
    const portfolio = await this.repo.fetchPortfolio(id)
    if (this.current(generation)) this.portfolio$.set(portfolio)
  }

  /** The Simulation Date's reads, side by side; a pending Radar is polled. */
  private async refresh(id: number, generation: number): Promise<void> {
    const [radar, portfolio, transactions, performance] = await Promise.allSettled([
      this.repo.fetchRadar(id),
      this.repo.fetchPortfolio(id),
      this.repo.fetchTransactions(id),
      this.repo.fetchPerformance(id),
    ])
    if (!this.current(generation)) return
    const set = <T>(result: PromiseSettledResult<T>, target: { set: (value: T) => void }, fallback: string) => {
      if (result.status === 'fulfilled') target.set(result.value)
      else this.actionError$.set(errorMessage(result.reason, fallback))
    }
    set(portfolio, this.portfolio$, 'Failed to load the Simulated Portfolio')
    set(transactions, this.transactions$, 'Failed to load the Transactions')
    set(performance, this.performance$, 'Failed to load the Performance Index')
    set(radar, this.radar$, 'Failed to load the Radar')
    if (radar.status === 'rejected' || radar.value.status === 'pending') this.schedulePoll(id, generation)
  }

  private schedulePoll(id: number, generation: number): void {
    if (!this.current(generation)) return
    this.stopPolling()
    this.pollTimer = setTimeout(async () => {
      this.pollTimer = null
      if (!this.current(generation)) return
      try {
        const radar = await this.repo.fetchRadar(id)
        if (!this.current(generation)) return
        this.radar$.set(radar)
        if (radar.status === 'pending') this.schedulePoll(id, generation)
      } catch {
        this.schedulePoll(id, generation)
      }
    }, this.pollMs)
  }
}
