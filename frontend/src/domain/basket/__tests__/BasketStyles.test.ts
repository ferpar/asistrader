import { describe, expect, it } from 'vitest'
import { observable } from '@legendapp/state'
import { BasketStore } from '../BasketStore'
import { mapBasket } from '../mappers'
import type { BasketChanges, IBasketRepository } from '../IBasketRepository'
import type { BenchmarkOverlayStore } from '../../benchmark/BenchmarkOverlayStore'
import type { IVigorRepository } from '../../vigor/IVigorRepository'
import type { Basket, BasketStyle } from '../types'

const GROWTH: BasketStyle = {
  key: 'growth',
  name: 'Growth',
  driver: 'Future earnings growth',
  sensitivities: ['Capex', 'Innovation', 'Interest rates', 'Liquidity'],
}
const DEFENSIVE: BasketStyle = {
  key: 'defensive',
  name: 'Defensive',
  driver: 'Stability of demand',
  sensitivities: ['Recession', 'Uncertainty', 'Public spending'],
}

const mine: Basket = {
  id: 2,
  kind: 'personal',
  name: 'Mine',
  description: null,
  slug: null,
  style: GROWTH,
  members: [],
  memberMarkets: {},
}

function store(styles: () => Promise<BasketStyle[]>) {
  const repo = {
    fetchBaskets: async () => [mine],
    fetchBasketIndexes: async () => ({ data: {}, errors: {} }),
    fetchStyles: styles,
    updateBasket: async (id: number, changes: BasketChanges): Promise<Basket> => ({
      ...mine,
      id,
      name: changes.name ?? mine.name,
      style: changes.style === 'defensive' ? DEFENSIVE : null,
    }),
  } as unknown as IBasketRepository
  const benchmarks = {
    load: async () => {},
    series$: observable({}),
    errors$: observable({}),
    benchmarks$: observable([{ symbol: '^GSPC', name: 'S&P 500', listingCountry: 'US' }]),
  } as unknown as BenchmarkOverlayStore
  const vigor = {
    fetchBasketVigor: async () => ({}),
    fetchVigor: async () => ({}),
  } as unknown as IVigorRepository
  return new BasketStore(repo, benchmarks, vigor)
}

describe('Basket Styles', () => {
  it('maps a Basket\'s Style with its driver and sensitivities, or null', () => {
    const dto = { id: 1, kind: 'curated' as const, name: 'AI', description: null, slug: 'ai', members: [], member_markets: {} }
    expect(mapBasket({ ...dto, style: { ...GROWTH } }).style).toEqual(GROWTH)
    expect(mapBasket({ ...dto, style: null }).style).toBeNull()
  })

  it('loads the Styles with the ranking and puts each Basket\'s on its row', async () => {
    const s = store(async () => [GROWTH, DEFENSIVE])
    await s.loadRanking()

    expect(s.styles$.peek()).toEqual([GROWTH, DEFENSIVE])
    const rows = s.rows$.peek()
    expect(rows.find((r) => r.name === 'Mine')).toMatchObject({ style: GROWTH })
    expect(rows.find((r) => r.kind === 'benchmark')).not.toHaveProperty('style')
  })

  it('still ranks when the Styles are unavailable', async () => {
    const s = store(async () => {
      throw new Error('down')
    })
    await s.loadRanking()

    expect(s.error$.peek()).toBeNull()
    expect(s.rows$.peek()).toHaveLength(2)
    expect(s.styles$.peek()).toEqual([])
  })

  it('updates the row when a Personal Basket\'s Style is set or cleared', async () => {
    const s = store(async () => [GROWTH, DEFENSIVE])
    await s.loadRanking()
    const rowStyle = () => s.rows$.peek().find((r) => r.kind === 'personal' && r.id === 2)

    await s.updateBasket(2, { name: 'Mine', style: 'defensive' })
    expect(rowStyle()).toMatchObject({ style: DEFENSIVE })
    expect(s.baskets$.peek()[0].style).toEqual(DEFENSIVE)

    await s.updateBasket(2, { name: 'Mine', style: null })
    expect(rowStyle()).toMatchObject({ style: null })
  })
})
