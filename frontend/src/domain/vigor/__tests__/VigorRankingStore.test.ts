import { describe, expect, it } from 'vitest'
import { VigorRankingStore } from '../VigorRankingStore'
import type { IVigorRepository } from '../IVigorRepository'
import type { VigorHistory } from '../types'
import { mapVigorHistory } from '../mappers'
import { historyOf, vigorOf } from '../testing/fixtures'

class FakeRepo implements IVigorRepository {
  asked: string[] = []
  pending: { resolve: (h: VigorHistory) => void; reject: (e: Error) => void }[] = []
  async fetchVigor() {
    return {}
  }
  async fetchBasketVigor() {
    return {}
  }
  async fetchPortfolioVigor() {
    return vigorOf(50)
  }
  fetchBasketHistory(): Promise<VigorHistory> {
    this.asked.push('bcr')
    return new Promise((resolve, reject) => this.pending.push({ resolve, reject }))
  }
  fetchHoldingsHistory(portfolioId: number): Promise<VigorHistory> {
    this.asked.push(`ttrr:${portfolioId}`)
    return new Promise((resolve, reject) => this.pending.push({ resolve, reject }))
  }
}

describe('VigorRankingStore', () => {
  it('keeps BCR and each TTRR apart', async () => {
    const repo = new FakeRepo()
    const store = new VigorRankingStore(repo)
    const bcr = store.load({ kind: 'bcr' })
    const ttrr = store.load({ kind: 'ttrr', portfolioId: 7 })
    expect(repo.asked).toEqual(['bcr', 'ttrr:7'])
    expect(store.ranking({ kind: 'bcr' }).loading).toBe(true)
    repo.pending[0].resolve(historyOf(['2026-12-17'], [{ key: '1', rank: [1] }]))
    repo.pending[1].resolve(historyOf(['2026-12-17'], [{ key: 'AAPL', kind: 'instrument', rank: [1] }]))
    await Promise.all([bcr, ttrr])
    expect(store.ranking({ kind: 'bcr' }).history?.series[0].key).toBe('1')
    expect(store.ranking({ kind: 'ttrr', portfolioId: 7 }).history?.series[0].key).toBe('AAPL')
    expect(store.ranking({ kind: 'ttrr', portfolioId: 8 })).toEqual({ history: null, loading: false, error: null })
  })

  it('keeps the latest answer and the last history on a failed reload', async () => {
    const repo = new FakeRepo()
    const store = new VigorRankingStore(repo)
    const first = store.load({ kind: 'bcr' })
    const second = store.load({ kind: 'bcr' })
    repo.pending[1].resolve(historyOf(['2026-12-17'], [{ key: 'new', rank: [1] }]))
    await second
    repo.pending[0].resolve(historyOf(['2026-12-17'], [{ key: 'old', rank: [1] }]))
    await first
    expect(store.ranking({ kind: 'bcr' }).history?.series[0].key).toBe('new')

    const failed = store.load({ kind: 'bcr' })
    repo.pending[2].reject(new Error('Vigor history unavailable'))
    await failed
    const state = store.ranking({ kind: 'bcr' })
    expect(state.error).toBe('Vigor history unavailable')
    expect(state.loading).toBe(false)
    expect(state.history?.series[0].key).toBe('new')
  })
})

describe('mapVigorHistory', () => {
  it('names an unnamed series by its key', () => {
    const history = mapVigorHistory({
      start: '2026-12-16',
      end: '2026-12-17',
      dates: ['2026-12-16', '2026-12-17'],
      series: [
        { kind: 'instrument', key: 'XYZ', name: null, vigor: [null, 61.5], rank: [null, 1], through: '2026-12-17' },
      ],
    })
    expect(history.series[0]).toEqual({
      kind: 'instrument',
      key: 'XYZ',
      name: 'XYZ',
      vigor: [null, 61.5],
      rank: [null, 1],
      through: '2026-12-17',
    })
  })
})
