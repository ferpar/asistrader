import type { Ticker } from './types'
import type { TickerCreateRequest, TickerSuggestion } from '../../types/ticker'
import type { StartingPrice } from './startingPrice'

export interface ITickerRepository {
  fetchTickers(): Promise<Ticker[]>
  searchTickers(query: string): Promise<TickerSuggestion[]>
  createTicker(request: TickerCreateRequest): Promise<Ticker>
  /** The price a new Trade or Transaction starts from: the stored Quote, else the Last Close. */
  fetchStartingPrice(symbol: string): Promise<StartingPrice | null>
  /** Set (or clear, with null) the ticker's global Asset Class override. */
  setAssetClassOverride(
    symbol: string,
    assetClass: 'domestic_stock' | 'international_stock' | 'etf' | null,
  ): Promise<Ticker>
}
