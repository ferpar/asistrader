import type { AdvanceStep, OrderRequest, SimulationSettings } from './play'
import type { SimulatedRadar } from './simulatedRadar'
import type { SimulatedPortfolio, Simulation, SimulationOrder } from './types'

/**
 * The Simulation endpoints for playing one (#158): what its Player sees on
 * the Simulation Date and the choices it makes. Never anything else: the
 * browser receives nothing after the Simulation Date.
 */
export interface ISimulationPlayRepository {
  startSimulation(settings: SimulationSettings): Promise<Simulation>
  fetchSimulation(id: number): Promise<Simulation>
  /** The Simulation Date's Radar: `pending` until the worker stores it. */
  fetchRadar(id: number): Promise<SimulatedRadar>
  fetchPortfolio(id: number): Promise<SimulatedPortfolio>
  placeOrder(id: number, order: OrderRequest): Promise<SimulationOrder>
  cancelOrder(id: number, orderId: number): Promise<SimulationOrder>
  /** The Simulation after the move: `revealing` once it reached its Horizon. */
  advance(id: number, step: AdvanceStep): Promise<Simulation>
}
