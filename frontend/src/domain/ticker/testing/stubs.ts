import type { ITickerRepository } from '../ITickerRepository'
import type { Ticker } from '../types'
import type { TickerCreateRequest, TickerSuggestion } from '../../../types/ticker'
import type { StartingPrice } from '../startingPrice'
import { Decimal } from '../../shared/Decimal'

export function createStubTickerRepository(overrides?: Partial<ITickerRepository>): ITickerRepository {
  return {
    fetchTickers: async (): Promise<Ticker[]> => [],
    searchTickers: async (): Promise<TickerSuggestion[]> => [],
    createTicker: async (request: TickerCreateRequest): Promise<Ticker> => ({
      symbol: request.symbol,
      name: null,
      currency: null,
      priceHint: null,
      probability: Decimal.from(0.5),
      trendMeanGrowth: null,
      trendStdDeviation: null,
      bias: null,
      horizon: null,
      beta: null,
      strategyId: null,
      instrumentType: null,
      listingCountry: null,
      assetClassOverride: null,
      tradingViewCode: null,
      isin: null,
      description: null,
    }),
    setAssetClassOverride: async (symbol: string, assetClass): Promise<Ticker> => ({
      symbol,
      name: null,
      currency: null,
      priceHint: null,
      probability: null,
      trendMeanGrowth: null,
      trendStdDeviation: null,
      bias: null,
      horizon: null,
      beta: null,
      strategyId: null,
      instrumentType: null,
      listingCountry: null,
      assetClassOverride: assetClass,
      tradingViewCode: null,
      isin: null,
      description: null,
    }),
    fetchStartingPrice: async (): Promise<StartingPrice | null> => ({
      kind: 'quote',
      price: 100,
      asOf: null,
    }),
    ...overrides,
  }
}
