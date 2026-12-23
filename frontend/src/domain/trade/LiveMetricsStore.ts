import { observable, computed } from '@legendapp/state'
import { IPriceProvider } from './ITradeRepository'
import { TradeStore } from './TradeStore'
import { computeMetrics } from './computeMetrics'
import { fetchPricesInChunks } from './fetchPricesInChunks'
import { scheduleQuoteRereads, type QuoteRereadOptions } from './quoteRereads'
import type { PriceData, LiveMetrics } from './types'

export class LiveMetricsStore {
  readonly prices$ = observable<Record<string, PriceData>>({})
  readonly loading$ = observable(false)
  readonly error$ = observable<string | null>(null)

  /**
   * The request currently in flight, keyed by the symbol set it covers.
   *
   * Several components mount at once and each calls `refreshPrices()` from its
   * own effect (the trades table, the radar view, the drivers sections), and
   * the re-read schedule calls it too. Every one of those is a POST that
   * occupies a backend worker thread and a DB connection for the whole
   * round-trip, so concurrent callers share one request.
   */
  private inFlight: { key: string; promise: Promise<void> } | null = null

  /** When the last read settled (ms since the epoch), whoever asked for it. */
  private lastReadAt: number | null = null

  /** Stops the running re-read schedule; null when none is running. */
  private stopRereads: (() => void) | null = null

  /** Called after each scheduled re-read (`onReread`). */
  private readonly rereadListeners = new Set<() => void>()

  readonly metrics$ = computed<Record<number, LiveMetrics>>(() => {
    const activeTrades = this.tradeStore.activeTrades$.get()
    const prices = this.prices$.get()
    return computeMetrics(activeTrades, prices)
  })

  constructor(
    private readonly tradeStore: TradeStore,
    private readonly priceProvider: IPriceProvider,
  ) {}

  async refreshPrices(): Promise<void> {
    const activeTrades = this.tradeStore.activeTrades$.get()
    const symbols = [...new Set(activeTrades.map(t => t.ticker.toUpperCase()))].sort()

    if (symbols.length === 0) {
      this.prices$.set({})
      return
    }

    const key = symbols.join(',')
    if (this.inFlight?.key === key) return this.inFlight.promise

    const promise = this.fetch(symbols).finally(() => {
      if (this.inFlight?.key === key) this.inFlight = null
    })
    this.inFlight = { key, promise }
    return promise
  }

  /**
   * Re-read the Quotes of active Trades every 15 minutes while the tab is
   * visible (`scheduleQuoteRereads`). One schedule for the whole app: calling
   * this while one runs does nothing. Each re-read is `refreshPrices()`, so it
   * shares a request already in flight.
   */
  startRereading(options: Pick<QuoteRereadOptions, 'visibility'> = {}): void {
    if (this.stopRereads) return
    this.stopRereads = scheduleQuoteRereads({
      reread: async () => {
        await this.refreshPrices()
        this.rereadListeners.forEach((listener) => listener())
      },
      lastReadAt: () => this.lastReadAt,
      ...options,
    })
  }

  stopRereading(): void {
    this.stopRereads?.()
    this.stopRereads = null
  }

  /**
   * Call `listener` after each scheduled re-read, so figures other stores
   * measure at the Quotes (the Drivers analysis) are read again with them.
   * Returns an unsubscribe.
   */
  onReread(listener: () => void): () => void {
    this.rereadListeners.add(listener)
    return () => {
      this.rereadListeners.delete(listener)
    }
  }

  /** Fetch in chunks (`fetchPricesInChunks`), merging each chunk into
   * `prices$` as it arrives. Prices of symbols no longer requested are
   * dropped up front; the others keep their last value until refreshed. */
  private async fetch(symbols: string[]): Promise<void> {
    this.loading$.set(true)
    this.error$.set(null)
    const wanted = new Set(symbols)
    const kept = Object.fromEntries(Object.entries(this.prices$.peek()).filter(([s]) => wanted.has(s)))
    this.prices$.set(kept)
    try {
      const { error } = await fetchPricesInChunks(this.priceProvider, symbols, (chunk) => {
        this.prices$.set({ ...this.prices$.peek(), ...chunk })
      })
      this.error$.set(error)
    } finally {
      this.lastReadAt = Date.now()
      this.loading$.set(false)
    }
  }
}
