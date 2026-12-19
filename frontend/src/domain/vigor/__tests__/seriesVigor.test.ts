import { describe, expect, it } from 'vitest'
import { observable } from '@legendapp/state'
import { BasketStore } from '../../basket/BasketStore'
import { PortfolioStore } from '../../portfolio/PortfolioStore'
import type { IBasketRepository } from '../../basket/IBasketRepository'
import type { Basket } from '../../basket/types'
import type { BenchmarkOverlayStore } from '../../benchmark/BenchmarkOverlayStore'
import type { IPortfolioRepository } from '../../portfolio/IPortfolioRepository'
import type { IVigorRepository } from '../IVigorRepository'
import type { Vigor, VigorHistory } from '../types'
import { historyOf, vigorOf } from '../testing/fixtures'

/** Vigor reaching the Basket ranking rows and the Portfolio detail. */

const BASKETS: Basket[] = [
  { id: 1, kind: 'curated', name: 'Chips', description: null, slug: 'chips', style: null, members: ['NVDA'], memberMarkets: {} },
  { id: 2, kind: 'personal', name: 'Mine', description: null, slug: null, style: null, members: [], memberMarkets: {} },
]

class FakeVigor implements IVigorRepository {
  fail = false
  asked: string[][] = []
  async fetchVigor(symbols: string[]): Promise<Record<string, Vigor>> {
    this.asked.push(symbols)
    if (this.fail) throw new Error('down')
    return { '^GSPC': vigorOf(40) }
  }
  async fetchBasketVigor(): Promise<Record<number, Vigor>> {
    if (this.fail) throw new Error('down')
    return { 1: vigorOf(70) }
  }
  async fetchPortfolioVigor(): Promise<Vigor> {
    if (this.fail) throw new Error('down')
    return vigorOf(55)
  }
  async fetchBasketHistory(): Promise<VigorHistory> {
    return historyOf([])
  }
  async fetchHoldingsHistory(): Promise<VigorHistory> {
    return historyOf([])
  }
}

function basketStore(vigor: FakeVigor) {
  const repo = {
    fetchBaskets: async () => BASKETS,
    fetchBasketIndexes: async () => ({ data: {}, errors: {} }),
    fetchStyles: async () => [],
  } as unknown as IBasketRepository
  const benchmarks = {
    load: async () => {},
    series$: observable({}),
    errors$: observable({}),
    benchmarks$: observable([{ symbol: '^GSPC', name: 'S&P 500', listingCountry: 'US' }]),
  } as unknown as BenchmarkOverlayStore
  return new BasketStore(repo, benchmarks, vigor)
}

describe('Basket ranking Vigor', () => {
  it('gives each Basket its Basket Index Vigor and each benchmark its own', async () => {
    const vigor = new FakeVigor()
    const store = basketStore(vigor)
    await store.loadRanking()
    const byName = Object.fromEntries(store.rows$.get().map((r) => [r.name, r.vigor?.score]))
    expect(byName).toEqual({ Chips: 70, Mine: undefined, 'S&P 500': 40 })
    expect(vigor.asked).toEqual([['^GSPC']])
  })

  it('still ranks when Vigor is unavailable, unscored', async () => {
    const vigor = new FakeVigor()
    vigor.fail = true
    const store = basketStore(vigor)
    await store.loadRanking()
    expect(store.error$.get()).toBeNull()
    expect(store.rows$.get()).toHaveLength(3)
    expect(store.rows$.get().every((r) => r.vigor === undefined)).toBe(true)
  })
})

describe('Portfolio Vigor', () => {
  const repo = {
    fetchPortfolio: async (id: number) => ({ id, name: 'P', currency: 'USD' }),
    fetchSummary: async () => ({}),
    fetchTransactions: async () => [],
    fetchHistory: async () => ({ currency: 'USD', rows: [] }),
  } as unknown as IPortfolioRepository

  it('loads with the detail', async () => {
    const store = new PortfolioStore(repo, new FakeVigor())
    await store.loadDetail(7)
    expect(store.vigor$.get()?.score).toBe(55)
  })

  it('is null when it fails, leaving the detail usable', async () => {
    const vigor = new FakeVigor()
    vigor.fail = true
    const store = new PortfolioStore(repo, vigor)
    await store.loadDetail(7)
    expect(store.vigor$.get()).toBeNull()
    expect(store.detailError$.get()).toBeNull()
    expect(store.current$.get()?.id).toBe(7)
  })
})
