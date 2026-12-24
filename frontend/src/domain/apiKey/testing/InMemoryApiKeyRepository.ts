import type { IApiKeyRepository } from '../IApiKeyRepository'
import type { ApiKey, CreatedApiKey } from '../types'

/**
 * An API key repository kept in memory, behaving like the API: names are
 * trimmed and unique among live keys, a revoked key leaves the list, and the
 * key itself is returned only on creation. For tests.
 */
export class InMemoryApiKeyRepository implements IApiKeyRepository {
  private keys: ApiKey[] = []
  private nextId = 1
  /** The date the next key gets. */
  now = new Date('2026-12-24T12:00:00Z')
  /** Makes the next call fail with this message. */
  failNext: string | null = null

  private maybeFail(): void {
    if (this.failNext === null) return
    const message = this.failNext
    this.failNext = null
    throw new Error(message)
  }

  async fetchApiKeys(): Promise<ApiKey[]> {
    this.maybeFail()
    return [...this.keys]
  }

  async createApiKey(name: string): Promise<CreatedApiKey> {
    this.maybeFail()
    const trimmed = name.trim()
    if (!trimmed) throw new Error('A name is required')
    if (this.keys.some((k) => k.name === trimmed)) throw new Error(`You already have an API key named '${trimmed}'`)
    const id = this.nextId++
    const apiKey: ApiKey = { id, name: trimmed, scope: 'simulation', createdAt: new Date(this.now), lastUsedAt: null }
    this.keys.push(apiKey)
    return { apiKey, key: `ast_secret-${id}` }
  }

  async revokeApiKey(id: number): Promise<void> {
    this.maybeFail()
    if (!this.keys.some((k) => k.id === id)) throw new Error(`API key ${id} not found`)
    this.keys = this.keys.filter((k) => k.id !== id)
  }
}
