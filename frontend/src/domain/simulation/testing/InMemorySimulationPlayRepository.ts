import { Decimal } from '../../shared/Decimal'
import type { ISimulationPlayRepository } from '../ISimulationPlayRepository'
import { MIN_ADVANCE, type AdvanceStep, type OrderRequest, type SimulationSettings } from '../play'
import type { SimulatedRadar } from '../simulatedRadar'
import type { PerformancePoint, SimulatedPortfolio, Simulation, SimulationOrder, SimulationTransaction } from '../types'
import { simulationFixture } from './fixtures'

/** What the fake holds of one Simulation it referees. */
export interface PlayedSimulation {
  simulation: Simulation
  /** The Radar served for the Simulation Date; a test flips it to ready. */
  radar: SimulatedRadar
  portfolio: SimulatedPortfolio
  transactions?: SimulationTransaction[]
  performance?: PerformancePoint[]
  /** Sessions from the start to the Horizon. */
  horizonSessions: number
}

export function emptyPortfolio(capital = 10000, currency = 'EUR'): SimulatedPortfolio {
  return {
    sessionsElapsed: 0,
    date: null,
    currency,
    capital: Decimal.from(capital),
    cash: Decimal.from(capital),
    availableCash: Decimal.from(capital),
    totalValue: Decimal.from(capital),
    totalReturnPct: 0,
    performanceIndex: 100,
    holdings: [],
    pendingOrders: [],
  }
}

/**
 * The Simulation endpoints for playing, kept in memory, refereeing roughly
 * as the server does: orders stay pending until an advance (which clears
 * them; fills aren't modelled), an advance moves at least `MIN_ADVANCE`
 * sessions unless fewer are left, and reaching the Horizon makes the
 * Simulation `revealing`. Every advance makes the new date's Radar pending.
 */
export class InMemorySimulationPlayRepository implements ISimulationPlayRepository {
  played: PlayedSimulation[] = []
  started: SimulationSettings[] = []
  radarReads = 0
  /** Makes the next call to that method fail with this message. */
  failing: Partial<Record<keyof ISimulationPlayRepository, string>> = {}
  private nextOrderId = 100

  constructor(played: PlayedSimulation[] = []) {
    this.played = played
  }

  private check(method: keyof ISimulationPlayRepository): void {
    const message = this.failing[method]
    if (message === undefined) return
    delete this.failing[method]
    throw new Error(message)
  }

  find(id: number): PlayedSimulation {
    const found = this.played.find((p) => p.simulation.id === id)
    if (!found) throw new Error(`Simulation ${id} not found`)
    return found
  }

  async startSimulation(settings: SimulationSettings): Promise<Simulation> {
    this.check('startSimulation')
    this.started.push(settings)
    const id = Math.max(0, ...this.played.map((p) => p.simulation.id)) + 1
    const simulation = simulationFixture({
      id,
      mode: settings.mode,
      horizonMonths: settings.horizonMonths,
      sessionsElapsed: 0,
      currency: settings.currency ?? 'EUR',
      capital: Decimal.from(settings.capital ?? 10000),
    })
    this.played.push({
      simulation,
      radar: { status: 'pending', sessionsElapsed: 0 },
      portfolio: emptyPortfolio(settings.capital ?? 10000, simulation.currency),
      horizonSessions: settings.horizonMonths * 21,
    })
    return simulation
  }

  async fetchSimulation(id: number): Promise<Simulation> {
    this.check('fetchSimulation')
    return this.find(id).simulation
  }

  async fetchRadar(id: number): Promise<SimulatedRadar> {
    this.check('fetchRadar')
    this.radarReads++
    return this.find(id).radar
  }

  async fetchPortfolio(id: number): Promise<SimulatedPortfolio> {
    this.check('fetchPortfolio')
    return this.find(id).portfolio
  }

  async fetchTransactions(id: number): Promise<SimulationTransaction[]> {
    this.check('fetchTransactions')
    return this.find(id).transactions ?? []
  }

  async fetchPerformance(id: number): Promise<PerformancePoint[]> {
    this.check('fetchPerformance')
    return this.find(id).performance ?? []
  }

  async placeOrder(id: number, order: OrderRequest): Promise<SimulationOrder> {
    this.check('placeOrder')
    const played = this.find(id)
    if (played.simulation.status !== 'active') throw new Error('The Simulation reached its Horizon: no more choices')
    if (played.radar.status !== 'ready') throw new Error("The Simulation Date's Radar isn't ready yet")
    const placed: SimulationOrder = {
      id: this.nextOrderId++,
      side: order.side,
      instrument: order.instrument,
      amount: order.side === 'buy' ? Decimal.from(order.amount) : null,
      units: 'units' in order ? Decimal.from(order.units) : null,
      fraction: 'fraction' in order ? order.fraction : null,
      rationale: order.rationale?.trim() || null,
      status: 'pending',
      placedSession: played.simulation.sessionsElapsed,
      placedDate: played.simulation.simulationDate,
      note: null,
    }
    const available =
      order.side === 'buy' ? played.portfolio.availableCash.minus(Decimal.from(order.amount)) : played.portfolio.availableCash
    played.portfolio = {
      ...played.portfolio,
      availableCash: available,
      pendingOrders: [...played.portfolio.pendingOrders, placed],
    }
    return placed
  }

  async cancelOrder(id: number, orderId: number): Promise<SimulationOrder> {
    this.check('cancelOrder')
    const played = this.find(id)
    const order = played.portfolio.pendingOrders.find((o) => o.id === orderId)
    if (!order) throw new Error('Order not found')
    played.portfolio = {
      ...played.portfolio,
      availableCash: order.amount ? played.portfolio.availableCash.plus(order.amount) : played.portfolio.availableCash,
      pendingOrders: played.portfolio.pendingOrders.filter((o) => o.id !== orderId),
    }
    return { ...order, status: 'cancelled' }
  }

  async advance(id: number, step: AdvanceStep): Promise<Simulation> {
    this.check('advance')
    const played = this.find(id)
    const { simulation } = played
    if (simulation.status !== 'active') throw new Error('The Simulation reached its Horizon: no more choices')
    const left = played.horizonSessions - simulation.sessionsElapsed
    const sessions = step === 'horizon' ? left : step
    if (sessions > left) throw new Error("The clock can't move past the Horizon")
    if (sessions < MIN_ADVANCE && sessions !== left) throw new Error('The clock moves at least 5 sessions at a time')
    const elapsed = simulation.sessionsElapsed + sessions
    played.simulation = {
      ...simulation,
      sessionsElapsed: elapsed,
      status: elapsed === played.horizonSessions ? 'revealing' : 'active',
    }
    played.radar = { status: 'pending', sessionsElapsed: elapsed }
    played.portfolio = {
      ...played.portfolio,
      sessionsElapsed: elapsed,
      availableCash: played.portfolio.cash,
      pendingOrders: [],
    }
    return played.simulation
  }
}
