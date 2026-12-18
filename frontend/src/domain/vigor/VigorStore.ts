import { observable } from '@legendapp/state'
import type { IVigorRepository } from './IVigorRepository'
import type { Vigor } from './types'

/**
 * Instruments' Vigor, shared across pages like the IndicatorStore: loaded for
 * the whole universe by IndicatorBootstrap, once the indicator load has synced
 * the bars it reads. Keyed by upper-cased symbol.
 */
export class VigorStore {
  readonly vigor$ = observable<Record<string, Vigor>>({})
  readonly loading$ = observable(false)
  readonly error$ = observable<string | null>(null)
  /** Only the latest load writes, so a slow earlier answer can't overwrite it. */
  private latest = 0

  constructor(private readonly repo: IVigorRepository) {}

  async load(symbols: string[]): Promise<void> {
    const call = ++this.latest
    if (symbols.length === 0) {
      this.vigor$.set({})
      return
    }
    this.loading$.set(true)
    this.error$.set(null)
    try {
      const vigor = await this.repo.fetchVigor(symbols)
      if (call === this.latest) this.vigor$.set(vigor)
    } catch (err) {
      if (call === this.latest) this.error$.set(err instanceof Error ? err.message : 'Failed to load Vigor')
    } finally {
      if (call === this.latest) this.loading$.set(false)
    }
  }
}
