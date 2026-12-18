import type { IVigorRepository } from './IVigorRepository'
import type { Vigor } from './types'
import { mapVigor, type VigorDTO, type VigorResponseDTO } from './mappers'
import { buildHeaders, failure } from '../shared/httpHelpers'
import { fetchWithTimeout, MARKET_DATA_TIMEOUT_MS } from '../../api/http'

export class HttpVigorRepository implements IVigorRepository {
  constructor(
    private readonly baseUrl: string,
    private readonly getToken: () => string | null,
  ) {}

  async fetchVigor(symbols: string[]): Promise<Record<string, Vigor>> {
    const result: VigorResponseDTO = await this.request('/api/vigor', {
      method: 'POST',
      headers: buildHeaders(this.getToken, true),
      body: JSON.stringify({ symbols }),
    })
    return Object.fromEntries(
      Object.entries(result.data).map(([symbol, dto]) => [symbol.toUpperCase(), mapVigor(dto)]),
    )
  }

  async fetchBasketVigor(): Promise<Record<number, Vigor>> {
    const result: VigorResponseDTO = await this.request('/api/vigor/baskets', {
      headers: buildHeaders(this.getToken),
    })
    return Object.fromEntries(Object.entries(result.data).map(([id, dto]) => [Number(id), mapVigor(dto)]))
  }

  async fetchPortfolioVigor(portfolioId: number): Promise<Vigor> {
    const dto: VigorDTO = await this.request(`/api/vigor/portfolios/${portfolioId}`, {
      headers: buildHeaders(this.getToken),
    })
    return mapVigor(dto)
  }

  private async request<T>(path: string, init: RequestInit): Promise<T> {
    const response = await fetchWithTimeout(`${this.baseUrl}${path}`, init, MARKET_DATA_TIMEOUT_MS)
    if (!response.ok) throw await failure(response, `Failed to fetch Vigor: ${response.statusText}`)
    return response.json()
  }
}
