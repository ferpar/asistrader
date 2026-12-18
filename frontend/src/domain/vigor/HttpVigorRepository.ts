import type { IVigorRepository } from './IVigorRepository'
import type { Vigor } from './types'
import { mapVigor, type VigorResponseDTO } from './mappers'
import { buildHeaders, failure } from '../shared/httpHelpers'
import { fetchWithTimeout, MARKET_DATA_TIMEOUT_MS } from '../../api/http'

export class HttpVigorRepository implements IVigorRepository {
  constructor(
    private readonly baseUrl: string,
    private readonly getToken: () => string | null,
  ) {}

  async fetchVigor(symbols: string[]): Promise<Record<string, Vigor>> {
    const response = await fetchWithTimeout(
      `${this.baseUrl}/api/vigor`,
      {
        method: 'POST',
        headers: buildHeaders(this.getToken, true),
        body: JSON.stringify({ symbols }),
      },
      MARKET_DATA_TIMEOUT_MS,
    )
    if (!response.ok) throw await failure(response, `Failed to fetch Vigor: ${response.statusText}`)
    const result: VigorResponseDTO = await response.json()
    return Object.fromEntries(
      Object.entries(result.data).map(([symbol, dto]) => [symbol.toUpperCase(), mapVigor(dto)]),
    )
  }
}
