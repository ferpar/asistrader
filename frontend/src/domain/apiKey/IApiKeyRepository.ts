import type { ApiKey, CreatedApiKey } from './types'

export interface IApiKeyRepository {
  /** The signed-in user's live (unrevoked) keys, oldest first. */
  fetchApiKeys(): Promise<ApiKey[]>
  /** Create a `simulation` key under `name`; the result carries the key itself, once. */
  createApiKey(name: string): Promise<CreatedApiKey>
  /** Revoke a key: it is refused from then on. */
  revokeApiKey(id: number): Promise<void>
}
