import type { IConvictionRepository } from './IConvictionRepository'
import type { Conviction, ConvictionValue } from './types'
import type {
  ConvictionListResponse,
  ConvictionResponse,
  ConvictionSetRequest,
} from '../../types/conviction'
import { buildHeaders, failure } from '../shared/httpHelpers'
import { mapConviction } from './mappers'

export class HttpConvictionRepository implements IConvictionRepository {
  constructor(
    private readonly baseUrl: string,
    private readonly getToken: () => string | null,
  ) {}

  async fetchConvictions(): Promise<Conviction[]> {
    const response = await fetch(`${this.baseUrl}/api/convictions`, {
      headers: buildHeaders(this.getToken),
    })
    if (!response.ok) throw await failure(response, 'Failed to fetch convictions')
    const data: ConvictionListResponse = await response.json()
    return data.convictions.map(mapConviction)
  }

  async setConviction(symbol: string, value: ConvictionValue | null): Promise<Conviction> {
    const body: ConvictionSetRequest = { value }
    const response = await fetch(`${this.baseUrl}/api/convictions/${encodeURIComponent(symbol)}`, {
      method: 'PUT',
      headers: buildHeaders(this.getToken, true),
      body: JSON.stringify(body),
    })
    if (!response.ok) throw await failure(response, 'Failed to save the Conviction')
    const data: ConvictionResponse = await response.json()
    return mapConviction(data.conviction)
  }
}
