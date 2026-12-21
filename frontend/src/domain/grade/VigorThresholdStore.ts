import { observable } from '@legendapp/state'
import type { IVigorThresholdRepository, VigorThresholdScope } from './IVigorThresholdRepository'
import { DEFAULT_VIGOR_THRESHOLD, type VigorThreshold } from './types'

const errorMessage = (err: unknown, fallback: string) => (err instanceof Error ? err.message : fallback)

export const scopeKey = (scope: VigorThresholdScope) => `${scope.kind}:${scope.id}`

/**
 * The signed-in user's Vigor Thresholds, by scope ("portfolio:3",
 * "basket:7"), loaded when a table first needs one. Until it has loaded (or
 * when loading fails) a scope reads as the default, 50 ± 0. Scoped to the
 * signed-in user (`scopeToUser`, on login/logout): switching user empties it,
 * and a response for the previous user is dropped.
 */
export class VigorThresholdStore {
  byScope$ = observable<Record<string, VigorThreshold>>({})
  /** Why the last load or change of a scope failed. */
  errors$ = observable<Record<string, string>>({})
  saving$ = observable<Record<string, boolean>>({})

  private userId: number | null = null
  private generation = 0
  private readonly requested = new Set<string>()

  constructor(private readonly repo: IVigorThresholdRepository) {}

  async scopeToUser(userId: number | null): Promise<void> {
    if (userId === this.userId) return
    this.userId = userId
    this.generation += 1
    this.requested.clear()
    this.byScope$.set({})
    this.errors$.set({})
    this.saving$.set({})
  }

  /** The scope's threshold: the loaded one, else the default. */
  of(scope: VigorThresholdScope): VigorThreshold {
    return this.byScope$[scopeKey(scope)].get() ?? DEFAULT_VIGOR_THRESHOLD
  }

  /** Load the scope's threshold once (again after a user change). */
  async ensure(scope: VigorThresholdScope): Promise<void> {
    const key = scopeKey(scope)
    if (this.requested.has(key)) return
    this.requested.add(key)
    const generation = this.generation
    try {
      const threshold = await this.repo.fetchThreshold(scope)
      if (generation !== this.generation) return
      // Keep a change made while the load was in flight.
      if (this.byScope$[key].peek() === undefined) this.byScope$.set({ ...this.byScope$.peek(), [key]: threshold })
    } catch (err) {
      if (generation !== this.generation) return
      this.requested.delete(key)
      this.errors$[key].set(errorMessage(err, 'Failed to load the Vigor Threshold'))
    }
  }

  /** Change the scope's threshold. It applies at once; a failed save reverts it. */
  async set(scope: VigorThresholdScope, threshold: VigorThreshold): Promise<void> {
    const key = scopeKey(scope)
    const generation = this.generation
    const previous = this.byScope$[key].peek()
    this.byScope$.set({ ...this.byScope$.peek(), [key]: threshold })
    this.saving$[key].set(true)
    this.errors$[key].delete()
    try {
      const saved = await this.repo.setThreshold(scope, threshold)
      if (generation !== this.generation) return
      // A later change may have superseded this one.
      if (this.byScope$[key].peek() === threshold) this.byScope$.set({ ...this.byScope$.peek(), [key]: saved })
    } catch (err) {
      if (generation !== this.generation) return
      if (this.byScope$[key].peek() === threshold) {
        const next = { ...this.byScope$.peek() }
        if (previous === undefined) delete next[key]
        else next[key] = previous
        this.byScope$.set(next)
      }
      this.errors$[key].set(errorMessage(err, 'Failed to save the Vigor Threshold'))
    } finally {
      if (generation === this.generation) this.saving$[key].delete()
    }
  }

  errorOf(scope: VigorThresholdScope): string | null {
    return this.errors$[scopeKey(scope)].get() ?? null
  }

  isSaving(scope: VigorThresholdScope): boolean {
    return this.saving$[scopeKey(scope)].get() === true
  }
}
