import type { IApiKeyRepository } from './IApiKeyRepository'
import type { ApiKey, CreatedApiKey } from './types'
import type { ApiKeyCreatedResponse, ApiKeyCreateRequest, ApiKeyListResponse } from '../../types/apiKey'
import { buildHeaders, failure } from '../shared/httpHelpers'
import { mapApiKey, mapCreatedApiKey } from './mappers'

export class HttpApiKeyRepository implements IApiKeyRepository {
  constructor(
    private readonly baseUrl: string,
    private readonly getToken: () => string | null,
  ) {}

  async fetchApiKeys(): Promise<ApiKey[]> {
    const response = await fetch(`${this.baseUrl}/api/api-keys`, {
      headers: buildHeaders(this.getToken),
    })
    if (!response.ok) throw await failure(response, 'Failed to fetch API keys')
    const data: ApiKeyListResponse = await response.json()
    return data.api_keys.map(mapApiKey)
  }

  async createApiKey(name: string): Promise<CreatedApiKey> {
    const body: ApiKeyCreateRequest = { name }
    const response = await fetch(`${this.baseUrl}/api/api-keys`, {
      method: 'POST',
      headers: buildHeaders(this.getToken, true),
      body: JSON.stringify(body),
    })
    if (!response.ok) throw await failure(response, 'Failed to create the API key')
    const data: ApiKeyCreatedResponse = await response.json()
    return mapCreatedApiKey(data)
  }

  async revokeApiKey(id: number): Promise<void> {
    const response = await fetch(`${this.baseUrl}/api/api-keys/${id}`, {
      method: 'DELETE',
      headers: buildHeaders(this.getToken),
    })
    if (!response.ok) throw await failure(response, 'Failed to revoke the API key')
  }
}
