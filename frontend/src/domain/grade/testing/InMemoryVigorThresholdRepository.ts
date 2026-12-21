import type { IVigorThresholdRepository, VigorThresholdScope } from '../IVigorThresholdRepository'
import { DEFAULT_VIGOR_THRESHOLD, type VigorThreshold } from '../types'
import { scopeKey, VigorThresholdStore } from '../VigorThresholdStore'

/** Vigor Thresholds kept in memory, per user, behaving like the API. For tests. */
export class InMemoryVigorThresholdRepository implements IVigorThresholdRepository {
  private readonly byUser = new Map<number, Map<string, VigorThreshold>>()
  userId = 1
  /** Makes the next call fail with this message. */
  failNext: string | null = null
  calls = 0

  private thresholds(): Map<string, VigorThreshold> {
    let map = this.byUser.get(this.userId)
    if (!map) {
      map = new Map()
      this.byUser.set(this.userId, map)
    }
    return map
  }

  private maybeFail(): void {
    this.calls += 1
    if (this.failNext === null) return
    const message = this.failNext
    this.failNext = null
    throw new Error(message)
  }

  async fetchThreshold(scope: VigorThresholdScope): Promise<VigorThreshold> {
    this.maybeFail()
    return this.thresholds().get(scopeKey(scope)) ?? DEFAULT_VIGOR_THRESHOLD
  }

  async setThreshold(scope: VigorThresholdScope, threshold: VigorThreshold): Promise<VigorThreshold> {
    this.maybeFail()
    this.thresholds().set(scopeKey(scope), { ...threshold })
    return { ...threshold }
  }
}

/** A VigorThresholdStore with every scope at its default, for test containers. */
export function emptyVigorThresholdStore(): VigorThresholdStore {
  return new VigorThresholdStore(new InMemoryVigorThresholdRepository())
}
