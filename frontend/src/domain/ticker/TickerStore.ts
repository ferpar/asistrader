import { observable } from '@legendapp/state'
import type { ITickerRepository } from './ITickerRepository'
import type { Ticker } from './types'
import type { TickerCreateRequest, TickerSuggestion } from '../../types/ticker'
import type { StartingPrice } from './startingPrice'

export class TickerStore {
  tickers$ = observable<Ticker[]>([])
  loading$ = observable(false)

  constructor(private repo: ITickerRepository) {}

  async loadTickers(): Promise<void> {
    this.loading$.set(true)
    try {
      const tickers = await this.repo.fetchTickers()
      this.tickers$.set(tickers)
    } finally {
      this.loading$.set(false)
    }
  }

  async searchTickers(query: string): Promise<TickerSuggestion[]> {
    return this.repo.searchTickers(query)
  }

  async createTicker(request: TickerCreateRequest): Promise<Ticker> {
    const ticker = await this.repo.createTicker(request)
    this.tickers$.set([...this.tickers$.get(), ticker])
    return ticker
  }

  /** Set (or clear, with null) a ticker's global Asset Class override. */
  async setAssetClassOverride(
    symbol: string,
    assetClass: Ticker['assetClassOverride'],
  ): Promise<Ticker> {
    const ticker = await this.repo.setAssetClassOverride(symbol, assetClass)
    this.tickers$.set(this.tickers$.get().map((t) => (t.symbol === ticker.symbol ? ticker : t)))
    return ticker
  }

  /** The price a new Trade or Transaction starts from: the stored Quote,
   *  else the Last Close; null when there's neither. */
  async fetchStartingPrice(symbol: string): Promise<StartingPrice | null> {
    return this.repo.fetchStartingPrice(symbol)
  }
}
