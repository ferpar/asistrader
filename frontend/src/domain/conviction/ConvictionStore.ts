import { observable } from '@legendapp/state'
import type { IConvictionRepository } from './IConvictionRepository'
import type { Conviction, ConvictionValue } from './types'

const errorMessage = (err: unknown, fallback: string) => (err instanceof Error ? err.message : fallback)

/**
 * The signed-in user's Convictions, by symbol (upper case). One store serves
 * every table, so a Conviction set in Holdings shows in Basket members too.
 * Scoped to the signed-in user (`scopeToUser`, on login/logout): switching
 * user empties it before loading theirs, and a response for the previous user
 * is dropped, so another user's Conviction never shows.
 */
export class ConvictionStore {
  bySymbol$ = observable<Record<string, Conviction>>({})
  loading$ = observable(false)
  /** Why the list failed to load. */
  error$ = observable<string | null>(null)
  /** Symbols with a change in flight. */
  saving$ = observable<Record<string, boolean>>({})
  /** Why the last change to a symbol failed. */
  saveErrors$ = observable<Record<string, string>>({})

  private userId: number | null = null
  /** Bumped on every user change; a response from an older one is dropped. */
  private generation = 0

  constructor(private readonly repo: IConvictionRepository) {}

  /** Point the store at `userId` (null on logout) and load their Convictions. */
  async scopeToUser(userId: number | null): Promise<void> {
    if (userId === this.userId) return
    this.userId = userId
    this.generation += 1
    this.bySymbol$.set({})
    this.saving$.set({})
    this.saveErrors$.set({})
    this.error$.set(null)
    if (userId !== null) await this.load()
  }

  async load(): Promise<void> {
    const generation = this.generation
    this.loading$.set(true)
    this.error$.set(null)
    try {
      const convictions = await this.repo.fetchConvictions()
      if (generation !== this.generation) return
      this.bySymbol$.set(Object.fromEntries(convictions.map((c) => [c.symbol.toUpperCase(), c])))
    } catch (err) {
      if (generation === this.generation) this.error$.set(errorMessage(err, 'Failed to load convictions'))
    } finally {
      if (generation === this.generation) this.loading$.set(false)
    }
  }

  /** Set the Conviction about `symbol`, or clear it with null. Failures land in `saveErrors$`. */
  async set(symbol: string, value: ConvictionValue | null): Promise<void> {
    const key = symbol.toUpperCase()
    const generation = this.generation
    this.saving$[key].set(true)
    this.saveErrors$[key].delete()
    try {
      const conviction = await this.repo.setConviction(key, value)
      if (generation !== this.generation) return
      // A new map, not a child set (which mutates in place), so tables
      // memoising rows on the map see the change.
      this.bySymbol$.set({ ...this.bySymbol$.peek(), [key]: conviction })
    } catch (err) {
      if (generation === this.generation) this.saveErrors$[key].set(errorMessage(err, 'Failed to save'))
    } finally {
      if (generation === this.generation) this.saving$[key].delete()
    }
  }

  of(symbol: string): Conviction | undefined {
    return this.bySymbol$[symbol.toUpperCase()].get()
  }

  valueOf(symbol: string): ConvictionValue | null {
    return this.of(symbol)?.value ?? null
  }

  isSaving(symbol: string): boolean {
    return this.saving$[symbol.toUpperCase()].get() === true
  }

  errorOf(symbol: string): string | null {
    return this.saveErrors$[symbol.toUpperCase()].get() ?? null
  }
}
