import type { ISimulationPlayRepository } from './ISimulationPlayRepository'
import type { AdvanceStep, OrderRequest, SimulationSettings } from './play'
import { mapSimulatedRadar, type SimulatedRadar } from './simulatedRadar'
import type { PerformancePoint, SimulatedPortfolio, Simulation, SimulationOrder, SimulationTransaction } from './types'
import type {
  SimulationAdvanceRequestDTO,
  SimulationDTO,
  SimulationOrderDTO,
  SimulationOrderRequestDTO,
  SimulationPerformanceResponse,
  SimulationPortfolioResponse,
  SimulationRadarResponse,
  SimulationTransactionListResponse,
  SimulationStartRequestDTO,
} from '../../types/simulation'
import { buildHeaders, failure } from '../shared/httpHelpers'
import { mapOrder, mapPerformance, mapPortfolio, mapSimulation, mapTransaction } from './mappers'

/** The start request, leaving out every setting not given (the server's defaults then). */
export function startRequestDTO(settings: SimulationSettings): SimulationStartRequestDTO {
  const dto: SimulationStartRequestDTO = { mode: settings.mode, horizon_months: settings.horizonMonths }
  if (settings.benchmark) dto.benchmark = settings.benchmark
  if (settings.currency) dto.currency = settings.currency
  if (settings.capital != null) dto.capital = settings.capital
  if (settings.fee != null) dto.fee = settings.fee
  if (settings.startDate && settings.mode === 'named') dto.start_date = settings.startDate
  return dto
}

export function orderRequestDTO(order: OrderRequest): SimulationOrderRequestDTO {
  const rationale = order.rationale?.trim() || undefined
  if (order.side === 'buy') return { side: 'buy', instrument: order.instrument, amount: order.amount, rationale }
  if ('units' in order) return { side: 'sell', instrument: order.instrument, units: order.units, rationale }
  return { side: 'sell', instrument: order.instrument, fraction: order.fraction, rationale }
}

export function advanceRequestDTO(step: AdvanceStep): SimulationAdvanceRequestDTO {
  return step === 'horizon' ? { to_horizon: true } : { sessions: step }
}

export class HttpSimulationPlayRepository implements ISimulationPlayRepository {
  constructor(
    private readonly baseUrl: string,
    private readonly getToken: () => string | null,
  ) {}

  private async request<T>(path: string, fallback: string, body?: unknown): Promise<T> {
    const response = await fetch(`${this.baseUrl}/api/simulations${path}`, {
      method: body === undefined ? 'GET' : 'POST',
      headers: buildHeaders(this.getToken, body !== undefined),
      body: body === undefined ? undefined : JSON.stringify(body),
    })
    if (!response.ok) throw await failure(response, fallback)
    return response.json()
  }

  async startSimulation(settings: SimulationSettings): Promise<Simulation> {
    return mapSimulation(
      await this.request<SimulationDTO>('', 'Failed to start the Simulation', startRequestDTO(settings)),
    )
  }

  async fetchSimulation(id: number): Promise<Simulation> {
    return mapSimulation(await this.request<SimulationDTO>(`/${id}`, 'Failed to fetch the Simulation'))
  }

  async fetchRadar(id: number): Promise<SimulatedRadar> {
    return mapSimulatedRadar(await this.request<SimulationRadarResponse>(`/${id}/radar`, 'Failed to fetch the Radar'))
  }

  async fetchPortfolio(id: number): Promise<SimulatedPortfolio> {
    return mapPortfolio(
      await this.request<SimulationPortfolioResponse>(`/${id}/portfolio`, 'Failed to fetch the Simulated Portfolio'),
    )
  }

  async fetchTransactions(id: number): Promise<SimulationTransaction[]> {
    const data = await this.request<SimulationTransactionListResponse>(
      `/${id}/transactions`,
      'Failed to fetch the Transactions',
    )
    return data.transactions.map(mapTransaction)
  }

  async fetchPerformance(id: number): Promise<PerformancePoint[]> {
    return mapPerformance(
      await this.request<SimulationPerformanceResponse>(`/${id}/performance`, 'Failed to fetch the Performance Index'),
    )
  }

  async placeOrder(id: number, order: OrderRequest): Promise<SimulationOrder> {
    return mapOrder(
      await this.request<SimulationOrderDTO>(`/${id}/orders`, 'Failed to place the order', orderRequestDTO(order)),
    )
  }

  async cancelOrder(id: number, orderId: number): Promise<SimulationOrder> {
    return mapOrder(
      await this.request<SimulationOrderDTO>(`/${id}/orders/${orderId}/cancel`, 'Failed to cancel the order', {}),
    )
  }

  async advance(id: number, step: AdvanceStep): Promise<Simulation> {
    return mapSimulation(
      await this.request<SimulationDTO>(`/${id}/advance`, 'Failed to advance the clock', advanceRequestDTO(step)),
    )
  }
}
