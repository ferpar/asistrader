import { observable } from '@legendapp/state'
import type { IVigorRepository } from './IVigorRepository'
import type { VigorHistory } from './types'

/** Which ranking: BCR, or one Portfolio's TTRR. */
export type RankingScope = { kind: 'bcr' } | { kind: 'ttrr'; portfolioId: number }

/** One ranking's history, as loaded. */
export interface RankingState {
  history: VigorHistory | null
  loading: boolean
  error: string | null
}

const EMPTY: RankingState = { history: null, loading: false, error: null }

export function scopeKey(scope: RankingScope): string {
  return scope.kind === 'bcr' ? 'bcr' : `ttrr:${scope.portfolioId}`
}

/**
 * The Vigor rankings over time, BCR and TTRR, read from the stored Vigor
 * history (ADR 0006): a year of it per scope, which the charts window
 * client-side. Each scope keeps the answer of its latest load, so a slow
 * earlier answer can't overwrite a newer one.
 */
export class VigorRankingStore {
  readonly rankings$ = observable<Record<string, RankingState>>({})
  private latest: Record<string, number> = {}

  constructor(private readonly repo: IVigorRepository) {}

  /** The scope's ranking; an empty, idle state before its first load. */
  ranking(scope: RankingScope): RankingState {
    return this.rankings$[scopeKey(scope)].get() ?? EMPTY
  }

  async load(scope: RankingScope): Promise<void> {
    const key = scopeKey(scope)
    const call = (this.latest[key] ?? 0) + 1
    this.latest[key] = call
    const current = this.rankings$[key].peek() ?? EMPTY
    this.rankings$[key].set({ ...current, loading: true, error: null })
    try {
      const history =
        scope.kind === 'bcr'
          ? await this.repo.fetchBasketHistory()
          : await this.repo.fetchHoldingsHistory(scope.portfolioId)
      if (call === this.latest[key]) this.rankings$[key].set({ history, loading: false, error: null })
    } catch (err) {
      if (call === this.latest[key]) {
        this.rankings$[key].set({
          ...(this.rankings$[key].peek() ?? EMPTY),
          loading: false,
          error: err instanceof Error ? err.message : 'Failed to load the Vigor ranking',
        })
      }
    }
  }
}
