import { observable } from '@legendapp/state'
import type { ISimulationPlayRepository } from './ISimulationPlayRepository'
import type { AdvanceStep, OrderRequest, SimulationSettings } from './play'
import type { SimulatedRadar } from './simulatedRadar'
import type { SimulatedPortfolio, Simulation } from './types'

const errorMessage = (err: unknown, fallback: string) => (err instanceof Error ? err.message : fallback)

/** How often a pending Radar is read again. */
export const RADAR_POLL_MS = 3000

/**
 * Playing one Simulation (#158): its settings, the Simulation Date's Radar
 * and its Simulated Portfolio, and the Player's choices (orders, the clock).
 * The server referees; a refused choice leaves its reason in `actionError$`.
 *
 * A Radar not stored yet is `pending` (reads never compute), so it is read
 * again every `pollMs` until ready. Once the Simulation reaches its Horizon
 * (`revealing`) there is nothing left to play: its Reveal is the review's.
 */
export class SimulationPlayStore {
  simulation$ = observable<Simulation | null>(null)
  radar$ = observable<SimulatedRadar | null>(null)
  portfolio$ = observable<SimulatedPortfolio | null>(null)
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

  /** Open a Simulation to play: its settings, Radar and Simulated Portfolio. */
  async open(id: number): Promise<void> {
    this.close()
    const generation = this.generation
    this.simulation$.set(null)
    this.radar$.set(null)
    this.portfolio$.set(null)
    this.error$.set(null)
    this.actionError$.set(null)
    this.loading$.set(true)
    try {
      const simulation = await this.repo.fetchSimulation(id)
      if (generation !== this.generation) return
      this.simulation$.set(simulation)
      await this.refresh(generation)
    } catch (err) {
      if (generation === this.generation) this.error$.set(errorMessage(err, 'Failed to load the Simulation'))
    } finally {
      if (generation === this.generation) this.loading$.set(false)
    }
  }

  /** Stop playing: no more polling, and any response still on its way is dropped. */
  close(): void {
    this.generation++
    if (this.pollTimer !== null) clearTimeout(this.pollTimer)
    this.pollTimer = null
  }

  async placeOrder(order: OrderRequest): Promise<boolean> {
    const simulation = this.simulation$.get()
    if (!simulation) return false
    return this.act('Failed to place the order', async () => {
      await this.repo.placeOrder(simulation.id, order)
      await this.reloadPortfolio(simulation.id)
    })
  }

  async cancelOrder(orderId: number): Promise<boolean> {
    const simulation = this.simulation$.get()
    if (!simulation) return false
    return this.act('Failed to cancel the order', async () => {
      await this.repo.cancelOrder(simulation.id, orderId)
      await this.reloadPortfolio(simulation.id)
    })
  }

  /** Move the clock; past it, the new date's Radar and Portfolio (or, at the Horizon, nothing more to play). */
  async advance(step: AdvanceStep): Promise<boolean> {
    const simulation = this.simulation$.get()
    if (!simulation) return false
    return this.act('Failed to advance the clock', async () => {
      const moved = await this.repo.advance(simulation.id, step)
      this.simulation$.set(moved)
      if (moved.status !== 'active') {
        this.close()
        return
      }
      this.radar$.set(null)
      await this.refresh(this.generation)
    })
  }

  private async act(fallback: string, action: () => Promise<void>): Promise<boolean> {
    this.busy$.set(true)
    this.actionError$.set(null)
    try {
      await action()
      return true
    } catch (err) {
      this.actionError$.set(errorMessage(err, fallback))
      return false
    } finally {
      this.busy$.set(false)
    }
  }

  private async reloadPortfolio(id: number): Promise<void> {
    const generation = this.generation
    const portfolio = await this.repo.fetchPortfolio(id)
    if (generation === this.generation) this.portfolio$.set(portfolio)
  }

  /** The Radar and the Portfolio of the Simulation Date, side by side; a pending Radar is polled. */
  private async refresh(generation: number): Promise<void> {
    const simulation = this.simulation$.get()
    if (!simulation) return
    const [radar, portfolio] = await Promise.allSettled([
      this.repo.fetchRadar(simulation.id),
      this.repo.fetchPortfolio(simulation.id),
    ])
    if (generation !== this.generation) return
    if (portfolio.status === 'fulfilled') this.portfolio$.set(portfolio.value)
    else this.actionError$.set(errorMessage(portfolio.reason, 'Failed to load the Simulated Portfolio'))
    if (radar.status === 'fulfilled') this.radar$.set(radar.value)
    else this.actionError$.set(errorMessage(radar.reason, 'Failed to load the Radar'))
    if (radar.status === 'rejected' || radar.value.status === 'pending') this.schedulePoll(simulation.id, generation)
  }

  private schedulePoll(id: number, generation: number): void {
    if (this.pollTimer !== null) clearTimeout(this.pollTimer)
    this.pollTimer = setTimeout(async () => {
      this.pollTimer = null
      if (generation !== this.generation) return
      try {
        const radar = await this.repo.fetchRadar(id)
        if (generation !== this.generation) return
        this.radar$.set(radar)
        if (radar.status === 'pending') this.schedulePoll(id, generation)
      } catch {
        if (generation === this.generation) this.schedulePoll(id, generation)
      }
    }, this.pollMs)
  }
}
