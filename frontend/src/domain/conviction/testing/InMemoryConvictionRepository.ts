import { ConvictionStore } from '../ConvictionStore'
import type { IConvictionRepository } from '../IConvictionRepository'
import type { Conviction, ConvictionValue } from '../types'

/**
 * A Conviction repository kept in memory, per user, behaving like the API:
 * each change appends a dated entry (newest first), setting the current value
 * again adds nothing, and one user never sees another's. For tests.
 */
export class InMemoryConvictionRepository implements IConvictionRepository {
  private readonly byUser = new Map<number, Map<string, Conviction>>()
  /** The signed-in user the calls act as. */
  userId = 1
  /** The date the next entry gets. */
  now = new Date('2026-12-18T12:00:00')
  /** Makes the next call fail with this message. */
  failNext: string | null = null

  private convictions(): Map<string, Conviction> {
    let map = this.byUser.get(this.userId)
    if (!map) {
      map = new Map()
      this.byUser.set(this.userId, map)
    }
    return map
  }

  private maybeFail(): void {
    if (this.failNext === null) return
    const message = this.failNext
    this.failNext = null
    throw new Error(message)
  }

  async fetchConvictions(): Promise<Conviction[]> {
    this.maybeFail()
    return [...this.convictions().values()]
  }

  async setConviction(symbol: string, value: ConvictionValue | null): Promise<Conviction> {
    this.maybeFail()
    const key = symbol.toUpperCase()
    const current = this.convictions().get(key) ?? { symbol: key, value: null, setAt: null, history: [] }
    if (current.value === value) return current
    const setAt = new Date(this.now)
    const next: Conviction = {
      symbol: key,
      value,
      setAt,
      history: [{ value, setAt }, ...current.history],
    }
    this.convictions().set(key, next)
    return next
  }
}

/** A ConvictionStore with no Convictions over an in-memory repository, for test containers. */
export function emptyConvictionStore(): ConvictionStore {
  return new ConvictionStore(new InMemoryConvictionRepository())
}
