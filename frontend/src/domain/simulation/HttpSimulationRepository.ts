import type { ISimulationRepository } from './ISimulationRepository'
import type {
  PerformancePoint,
  Reveal,
  SimulatedPortfolio,
  Simulation,
  SimulationTransaction,
  TrainingRecord,
} from './types'
import type {
  SimulationDTO,
  SimulationListResponse,
  SimulationPerformanceResponse,
  SimulationPortfolioResponse,
  SimulationRevealResponse,
  SimulationTransactionListResponse,
  TrainingRecordResponse,
} from '../../types/simulation'
import { buildHeaders, failure } from '../shared/httpHelpers'
import {
  mapPerformance,
  mapPortfolio,
  mapReveal,
  mapSimulation,
  mapTrainingRecord,
  mapTransaction,
} from './mappers'

export class HttpSimulationRepository implements ISimulationRepository {
  constructor(
    private readonly baseUrl: string,
    private readonly getToken: () => string | null,
  ) {}

  private async get<T>(path: string, fallback: string): Promise<T> {
    const response = await fetch(`${this.baseUrl}/api/simulations${path}`, {
      headers: buildHeaders(this.getToken),
    })
    if (!response.ok) throw await failure(response, fallback)
    return response.json()
  }

  async fetchSimulations(): Promise<Simulation[]> {
    const data = await this.get<SimulationListResponse>('', 'Failed to fetch Simulations')
    return data.simulations.map(mapSimulation)
  }

  async fetchSimulation(id: number): Promise<Simulation> {
    return mapSimulation(await this.get<SimulationDTO>(`/${id}`, 'Failed to fetch the Simulation'))
  }

  async fetchPortfolio(id: number): Promise<SimulatedPortfolio> {
    return mapPortfolio(
      await this.get<SimulationPortfolioResponse>(`/${id}/portfolio`, 'Failed to fetch the Simulated Portfolio'),
    )
  }

  async fetchTransactions(id: number): Promise<SimulationTransaction[]> {
    const data = await this.get<SimulationTransactionListResponse>(
      `/${id}/transactions`,
      'Failed to fetch the Transactions',
    )
    return data.transactions.map(mapTransaction)
  }

  async fetchPerformance(id: number): Promise<PerformancePoint[]> {
    return mapPerformance(
      await this.get<SimulationPerformanceResponse>(`/${id}/performance`, 'Failed to fetch the Performance Index'),
    )
  }

  async fetchReveal(id: number): Promise<Reveal> {
    return mapReveal(await this.get<SimulationRevealResponse>(`/${id}/reveal`, 'Failed to fetch the Reveal'))
  }

  async fetchTrainingRecord(): Promise<TrainingRecord> {
    return mapTrainingRecord(
      await this.get<TrainingRecordResponse>('/training-record', 'Failed to fetch the Training Record'),
    )
  }
}
