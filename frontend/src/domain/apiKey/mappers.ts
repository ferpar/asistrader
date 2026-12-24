import type { ApiKeyCreatedResponse, ApiKeyDTO } from '../../types/apiKey'
import type { ApiKey, CreatedApiKey } from './types'

export function mapApiKey(dto: ApiKeyDTO): ApiKey {
  return {
    id: dto.id,
    name: dto.name,
    scope: dto.scope,
    createdAt: new Date(dto.created_at),
    lastUsedAt: dto.last_used_at === null ? null : new Date(dto.last_used_at),
  }
}

export function mapCreatedApiKey(dto: ApiKeyCreatedResponse): CreatedApiKey {
  return { apiKey: mapApiKey(dto.api_key), key: dto.key }
}
