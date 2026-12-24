import { observable } from '@legendapp/state'
import type { IApiKeyRepository } from './IApiKeyRepository'
import type { ApiKey } from './types'

const errorMessage = (err: unknown, fallback: string) => (err instanceof Error ? err.message : fallback)

/**
 * The signed-in user's API keys, for the API keys settings page. `load` (on
 * the page's mount) starts afresh, so neither another session's list nor a
 * key revealed earlier survives a visit. A key just created is held in
 * `revealed$`, the only time it is readable, until dismissed.
 */
export class ApiKeyStore {
  keys$ = observable<ApiKey[]>([])
  loading$ = observable(false)
  /** Why the list failed to load. */
  error$ = observable<string | null>(null)
  creating$ = observable(false)
  createError$ = observable<string | null>(null)
  /** The key just created, shown once. */
  revealed$ = observable<{ name: string; key: string } | null>(null)
  /** Ids of keys with a revocation in flight. */
  revoking$ = observable<Record<number, boolean>>({})
  revokeError$ = observable<string | null>(null)

  /** Bumped on every load; a response from an older one is dropped. */
  private generation = 0

  constructor(private readonly repo: IApiKeyRepository) {}

  async load(): Promise<void> {
    const generation = ++this.generation
    this.keys$.set([])
    this.revealed$.set(null)
    this.error$.set(null)
    this.createError$.set(null)
    this.revokeError$.set(null)
    this.loading$.set(true)
    try {
      const keys = await this.repo.fetchApiKeys()
      if (generation === this.generation) this.keys$.set(keys)
    } catch (err) {
      if (generation === this.generation) this.error$.set(errorMessage(err, 'Failed to load API keys'))
    } finally {
      if (generation === this.generation) this.loading$.set(false)
    }
  }

  /** Create a key under `name`, revealing it; true when it was created. */
  async create(name: string): Promise<boolean> {
    const generation = this.generation
    this.creating$.set(true)
    this.createError$.set(null)
    try {
      const { apiKey, key } = await this.repo.createApiKey(name)
      if (generation !== this.generation) return false
      this.keys$.set([...this.keys$.peek(), apiKey])
      this.revealed$.set({ name: apiKey.name, key })
      return true
    } catch (err) {
      if (generation === this.generation) this.createError$.set(errorMessage(err, 'Failed to create the API key'))
      return false
    } finally {
      if (generation === this.generation) this.creating$.set(false)
    }
  }

  dismissRevealed(): void {
    this.revealed$.set(null)
  }

  async revoke(id: number): Promise<void> {
    const generation = this.generation
    this.revoking$[id].set(true)
    this.revokeError$.set(null)
    try {
      await this.repo.revokeApiKey(id)
      if (generation !== this.generation) return
      this.keys$.set(this.keys$.peek().filter((k) => k.id !== id))
    } catch (err) {
      if (generation === this.generation) this.revokeError$.set(errorMessage(err, 'Failed to revoke the API key'))
    } finally {
      if (generation === this.generation) this.revoking$[id].delete()
    }
  }

  isRevoking(id: number): boolean {
    return this.revoking$[id].get() === true
  }
}
