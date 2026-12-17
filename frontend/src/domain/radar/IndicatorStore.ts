import { observable } from '@legendapp/state'
import type { IRadarRepository } from './IRadarRepository'
import type { IPriceProvider } from '../trade/ITradeRepository'
import { fetchPricesInChunks } from '../trade/fetchPricesInChunks'
import type { TickerIndicators } from './types'
import { buildTickerIndicators } from './indicatorBuild'
import { startDate, SYNC_THROTTLE_MS } from '../shared/marketDataWindow'

/** The screened/observed universe: watchlist ∪ non-canceled traded tickers. */
export function computeUniverse(
  watchlist: string[],
  trades: { ticker: string; status: string }[],
): string[] {
  const traded = trades.filter((t) => t.status !== 'canceled').map((t) => t.ticker.toUpperCase())
  return Array.from(new Set([...watchlist.map((s) => s.toUpperCase()), ...traded]))
}

/** One string per set of symbols, whatever their order or case. */
export function universeKey(symbols: string[]): string {
  return Array.from(new Set(symbols.map((s) => s.toUpperCase()))).sort().join(',')
}

/**
 * Single owner of ticker loading + indicator calculation, shared across pages.
 * Both Radar (which filters it for display) and Screening read `indicators$`,
 * so neither page's lifecycle scopes the other's data. The universe is pushed in
 * via `load()` from a common ancestor (see IndicatorBootstrap), keeping this
 * store free of any dependency on the Radar/Trade stores.
 */
export class IndicatorStore {
  readonly indicators$ = observable<TickerIndicators[]>([])
  // Live quotes (symbol → price), overlaid on each card's headline price so it
  // matches the trade dialog. The indicators themselves stay on daily closes.
  readonly livePrices$ = observable<Record<string, number>>({})
  readonly loading$ = observable(false)
  readonly error$ = observable<string | null>(null)
  private lastSyncTime = 0
  private lastSymbols: string[] = []
  // The load running now, if any: a second, unforced load of the same symbols
  // joins it instead of syncing, fetching and quoting them all again.
  private inFlight: { key: string; promise: Promise<void> } | null = null

  constructor(
    private readonly repo: IRadarRepository,
    private readonly priceProvider: IPriceProvider,
  ) {}

  /** Load indicators for `symbols` (throttled market-data sync), into
   * `indicators$`. While a load of the same symbols is running, an unforced
   * call returns that load. */
  load(symbols: string[], force = false): Promise<void> {
    const key = universeKey(symbols)
    if (!force && this.inFlight?.key === key) return this.inFlight.promise
    const promise = this.run(symbols, force).finally(() => {
      if (this.inFlight?.promise === promise) this.inFlight = null
    })
    this.inFlight = { key, promise }
    return promise
  }

  private async run(symbols: string[], force: boolean): Promise<void> {
    this.lastSymbols = symbols
    if (symbols.length === 0) {
      this.indicators$.set([])
      return
    }

    this.loading$.set(true)
    this.error$.set(null)
    try {
      const start = startDate()
      const now = Date.now()
      if (force || now - this.lastSyncTime > SYNC_THROTTLE_MS) {
        await this.repo.syncMarketData(symbols, start)
        this.lastSyncTime = Date.now()
      }
      const result = await this.repo.fetchBulkMarketData(symbols, start)
      this.indicators$.set(
        symbols.map((s) => buildTickerIndicators(s, result.data[s] ?? [], result.errors[s] ?? null)),
      )
      // Fire-and-forget: the grid renders on closes immediately and the live
      // overlay fills in when the (cached) batch quote returns.
      void this.refreshLivePrices(symbols)
    } catch (err) {
      this.error$.set(err instanceof Error ? err.message : 'Failed to load indicators')
    } finally {
      this.loading$.set(false)
    }
  }

  /** Fetch live quotes for `symbols` in chunks and overlay each chunk onto
   * the cards as it arrives. Non-fatal: a card whose chunk fails keeps its
   * last overlay, or shows the daily close. */
  async refreshLivePrices(symbols: string[]): Promise<void> {
    if (symbols.length === 0) {
      this.livePrices$.set({})
      return
    }
    const wanted = new Set(symbols.map((s) => s.toUpperCase()))
    this.livePrices$.set(
      Object.fromEntries(Object.entries(this.livePrices$.peek()).filter(([s]) => wanted.has(s))),
    )
    await fetchPricesInChunks(this.priceProvider, symbols, (prices) => {
      const map: Record<string, number> = {}
      for (const [sym, data] of Object.entries(prices)) {
        if (data.valid && data.price != null) map[sym.toUpperCase()] = data.price.toNumber()
      }
      this.livePrices$.set({ ...this.livePrices$.peek(), ...map })
    })
  }

  /** Re-run the most recent load (e.g. a manual refresh), forcing a data sync. */
  reload(force = true): Promise<void> {
    return this.load(this.lastSymbols, force)
  }
}
