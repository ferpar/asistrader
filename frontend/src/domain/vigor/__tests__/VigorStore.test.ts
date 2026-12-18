import { describe, expect, it } from 'vitest'
import { VigorStore } from '../VigorStore'
import type { IVigorRepository } from '../IVigorRepository'
import type { Vigor, VigorHistory } from '../types'
import { mapVigor } from '../mappers'
import { historyOf, vigorOf } from '../testing/fixtures'

class FakeRepo implements IVigorRepository {
  calls: string[][] = []
  pending: ((v: Record<string, Vigor>) => void)[] = []
  async fetchVigor(symbols: string[]): Promise<Record<string, Vigor>> {
    this.calls.push(symbols)
    return new Promise((resolve) => this.pending.push(resolve))
  }
  async fetchBasketVigor(): Promise<Record<number, Vigor>> {
    return {}
  }
  async fetchPortfolioVigor(): Promise<Vigor> {
    return vigorOf(50)
  }
  async fetchBasketHistory(): Promise<VigorHistory> {
    return historyOf([])
  }
  async fetchHoldingsHistory(): Promise<VigorHistory> {
    return historyOf([])
  }
}

describe('VigorStore', () => {
  it('holds what the latest load returned', async () => {
    const repo = new FakeRepo()
    const store = new VigorStore(repo)
    const first = store.load(['AAA'])
    const second = store.load(['AAA', 'BBB'])
    expect(store.loading$.get()).toBe(true)
    repo.pending[1]({ AAA: vigorOf(70), BBB: vigorOf(20) })
    await second
    // The earlier, slower answer doesn't overwrite it.
    repo.pending[0]({ AAA: vigorOf(10) })
    await first
    expect(store.vigor$.get().AAA.score).toBe(70)
    expect(store.vigor$.get().BBB.score).toBe(20)
    expect(store.loading$.get()).toBe(false)
  })

  it('keeps the error of a failed load', async () => {
    const repo = new FakeRepo()
    repo.fetchVigor = async () => Promise.reject(new Error('Market data unavailable'))
    const store = new VigorStore(repo)
    await store.load(['AAA'])
    expect(store.error$.get()).toBe('Market data unavailable')
    expect(store.loading$.get()).toBe(false)
  })

  it('empties for no symbols without asking', async () => {
    const repo = new FakeRepo()
    const store = new VigorStore(repo)
    await store.load([])
    expect(repo.calls).toEqual([])
    expect(store.vigor$.get()).toEqual({})
  })
})

describe('mapVigor', () => {
  it('maps the API shape to camelCase metric keys', () => {
    const vigor = mapVigor({
      score: 40,
      as_of: '2026-11-24',
      metrics: [
        { key: 'trend_rate', value: 0.1, normalized: 0.4, weight: 0.3, contribution: 12 },
        { key: 'rsi_band', value: null, normalized: null, weight: 0.15, contribution: null },
      ],
    })
    expect(vigor.asOf).toBe('2026-11-24')
    expect(vigor.metrics.map((m) => m.key)).toEqual(['trendRate', 'rsiBand'])
    expect(vigor.metrics[1].contribution).toBeNull()
  })
})
