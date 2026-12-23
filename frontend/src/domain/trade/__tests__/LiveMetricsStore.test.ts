import { describe, it, expect, vi, afterEach } from 'vitest'
import { Decimal } from '../../shared/Decimal'
import { TradeStore } from '../TradeStore'
import { LiveMetricsStore } from '../LiveMetricsStore'
import { createStubTradeRepository, createStubPriceProvider } from '../testing/stubs'
import { buildTrade, buildPriceData } from '../testing/fixtures'
import { QUOTE_REREAD_INTERVAL_MS, type PageVisibility } from '../quoteRereads'
import type { PriceData } from '../types'

function setup(overrides?: {
  trades?: ReturnType<typeof buildTrade>[]
  prices?: Record<string, PriceData>
}) {
  const trades = overrides?.trades ?? []
  const prices = overrides?.prices ?? {}

  const repo = createStubTradeRepository({ fetchTrades: async () => trades })
  const provider = createStubPriceProvider({ fetchBatchPrices: async () => prices })
  const tradeStore = new TradeStore(repo)
  const metricsStore = new LiveMetricsStore(tradeStore, provider)

  return { tradeStore, metricsStore, provider }
}

describe('LiveMetricsStore', () => {
  it('refreshPrices fetches for active trade symbols', async () => {
    const trades = [
      buildTrade({ id: 1, status: 'open', ticker: 'AAPL' }),
      buildTrade({ id: 2, status: 'plan', ticker: 'MSFT' }),
      buildTrade({ id: 3, status: 'close', ticker: 'GOOG' }),
    ]
    const fetchBatchPrices = vi.fn().mockResolvedValue({
      AAPL: buildPriceData({ price: Decimal.from(155) }),
      MSFT: buildPriceData({ price: Decimal.from(310) }),
    })

    const repo = createStubTradeRepository({ fetchTrades: async () => trades })
    const provider = createStubPriceProvider({ fetchBatchPrices })
    const tradeStore = new TradeStore(repo)
    const metricsStore = new LiveMetricsStore(tradeStore, provider)

    await tradeStore.loadTrades()
    await metricsStore.refreshPrices()

    // Should only request AAPL and MSFT (active trades), not GOOG (closed)
    expect(fetchBatchPrices).toHaveBeenCalledWith(expect.arrayContaining(['AAPL', 'MSFT']))
    expect(fetchBatchPrices).toHaveBeenCalledWith(expect.not.arrayContaining(['GOOG']))
  })

  it('refreshPrices skips when no active trades', async () => {
    const fetchBatchPrices = vi.fn().mockResolvedValue({})
    const repo = createStubTradeRepository({ fetchTrades: async () => [buildTrade({ status: 'close' })] })
    const provider = createStubPriceProvider({ fetchBatchPrices })
    const tradeStore = new TradeStore(repo)
    const metricsStore = new LiveMetricsStore(tradeStore, provider)

    await tradeStore.loadTrades()
    await metricsStore.refreshPrices()

    expect(fetchBatchPrices).not.toHaveBeenCalled()
    expect(metricsStore.prices$.get()).toEqual({})
  })

  it('metrics$ computed correctly from prices + active trades', async () => {
    const trades = [
      buildTrade({ id: 1, status: 'open', ticker: 'AAPL', entryPrice: Decimal.from(150), stopLoss: Decimal.from(140), takeProfit: Decimal.from(170), units: 10 }),
    ]
    const prices = {
      AAPL: buildPriceData({ price: Decimal.from(160) }),
    }
    const { tradeStore, metricsStore } = setup({ trades, prices })

    await tradeStore.loadTrades()
    await metricsStore.refreshPrices()

    const metrics = metricsStore.metrics$.get()
    expect(metrics[1]).toBeDefined()
    expect(metrics[1].currentPrice!.toNumber()).toBe(160)
    // distanceToSL = (160 - 150) / (140 - 150) = 10 / -10 = -1.0 (-100%)
    expect(metrics[1].distanceToSL!.toNumber()).toBe(-1)
    // distanceToTP = (160 - 150) / (170 - 150) = 10 / 20 = 0.5 (50%)
    expect(metrics[1].distanceToTP!.toNumber()).toBe(0.5)
    // distanceToPE = (160 - 150) / 150 = 0.0667
    expect(metrics[1].distanceToPE!.toNumber()).toBeCloseTo(0.0667, 3)
    // unrealizedPnL = (160 - 150) * 10 = 100
    expect(metrics[1].unrealizedPnL!.toNumber()).toBeCloseTo(100)
    // unrealizedPnLPct = (160 - 150) / 150 = 0.0667
    expect(metrics[1].unrealizedPnLPct!.toNumber()).toBeCloseTo(0.0667, 3)
  })

  it('handles fetch errors', async () => {
    const trades = [buildTrade({ id: 1, status: 'open', ticker: 'AAPL' })]
    const repo = createStubTradeRepository({ fetchTrades: async () => trades })
    const provider = createStubPriceProvider({
      fetchBatchPrices: async () => { throw new Error('API down') },
    })
    const tradeStore = new TradeStore(repo)
    const metricsStore = new LiveMetricsStore(tradeStore, provider)

    await tradeStore.loadTrades()
    await metricsStore.refreshPrices()

    expect(metricsStore.error$.get()).toBe('API down')
    expect(metricsStore.loading$.get()).toBe(false)
  })
})

describe('LiveMetricsStore in-flight dedup', () => {
  it('collapses concurrent refreshes for the same symbols into one request', async () => {
    const trades = [
      buildTrade({ id: 1, status: 'open', ticker: 'AAPL' }),
      buildTrade({ id: 2, status: 'open', ticker: 'MSFT' }),
    ]
    let resolveFetch: (v: Record<string, PriceData>) => void = () => {}
    const fetchBatchPrices = vi.fn().mockImplementation(
      () => new Promise<Record<string, PriceData>>((resolve) => { resolveFetch = resolve }),
    )
    const repo = createStubTradeRepository({ fetchTrades: async () => trades })
    const tradeStore = new TradeStore(repo)
    const metricsStore = new LiveMetricsStore(tradeStore, createStubPriceProvider({ fetchBatchPrices }))
    await tradeStore.loadTrades()

    // Four components mounting at once, exactly as the dashboard does.
    const all = Promise.all([
      metricsStore.refreshPrices(),
      metricsStore.refreshPrices(),
      metricsStore.refreshPrices(),
      metricsStore.refreshPrices(),
    ])

    expect(fetchBatchPrices).toHaveBeenCalledOnce()

    resolveFetch({ AAPL: buildPriceData({ price: Decimal.from(155) }) })
    await all

    expect(fetchBatchPrices).toHaveBeenCalledOnce()
    expect(metricsStore.prices$.get().AAPL).toBeDefined()
  })

  it('allows a fresh request once the in-flight one settles', async () => {
    const trades = [buildTrade({ id: 1, status: 'open', ticker: 'AAPL' })]
    const fetchBatchPrices = vi.fn().mockResolvedValue({
      AAPL: buildPriceData({ price: Decimal.from(155) }),
    })
    const repo = createStubTradeRepository({ fetchTrades: async () => trades })
    const tradeStore = new TradeStore(repo)
    const metricsStore = new LiveMetricsStore(tradeStore, createStubPriceProvider({ fetchBatchPrices }))
    await tradeStore.loadTrades()

    await metricsStore.refreshPrices()
    await metricsStore.refreshPrices()

    expect(fetchBatchPrices).toHaveBeenCalledTimes(2)
  })

  it('does not wedge the store when the shared request fails', async () => {
    const trades = [buildTrade({ id: 1, status: 'open', ticker: 'AAPL' })]
    const fetchBatchPrices = vi
      .fn()
      .mockRejectedValueOnce(new Error('API down'))
      .mockResolvedValue({ AAPL: buildPriceData({ price: Decimal.from(155) }) })
    const repo = createStubTradeRepository({ fetchTrades: async () => trades })
    const tradeStore = new TradeStore(repo)
    const metricsStore = new LiveMetricsStore(tradeStore, createStubPriceProvider({ fetchBatchPrices }))
    await tradeStore.loadTrades()

    await Promise.all([metricsStore.refreshPrices(), metricsStore.refreshPrices()])
    expect(fetchBatchPrices).toHaveBeenCalledOnce()
    expect(metricsStore.error$.get()).toBe('API down')

    await metricsStore.refreshPrices()
    expect(fetchBatchPrices).toHaveBeenCalledTimes(2)
    expect(metricsStore.error$.get()).toBeNull()
  })
})

describe('LiveMetricsStore chunked fetching', () => {
  const openTrades = (tickers: string[]) =>
    tickers.map((ticker, i) => buildTrade({ id: i + 1, status: 'open', ticker }))
  const tickers = (n: number) => Array.from({ length: n }, (_, i) => `T${String(i).padStart(3, '0')}`)

  it('fetches a large set in chunks and merges every chunk', async () => {
    const all = tickers(65)
    const fetchBatchPrices = vi.fn(async (chunk: string[]) =>
      Object.fromEntries(chunk.map((s) => [s, buildPriceData({ price: Decimal.from(1) })])),
    )
    const tradeStore = new TradeStore(createStubTradeRepository({ fetchTrades: async () => openTrades(all) }))
    const metricsStore = new LiveMetricsStore(tradeStore, createStubPriceProvider({ fetchBatchPrices }))
    await tradeStore.loadTrades()

    await metricsStore.refreshPrices()

    expect(fetchBatchPrices).toHaveBeenCalledTimes(3)
    expect(Object.keys(metricsStore.prices$.get()).sort()).toEqual(all)
    expect(metricsStore.error$.get()).toBeNull()
  })

  it('keeps the chunks that arrived when one fails, and reports the failure', async () => {
    const all = tickers(65)
    const fetchBatchPrices = vi.fn(async (chunk: string[]) => {
      if (chunk.includes('T030')) throw new Error('market-data service timed out')
      return Object.fromEntries(chunk.map((s) => [s, buildPriceData({ price: Decimal.from(1) })]))
    })
    const tradeStore = new TradeStore(createStubTradeRepository({ fetchTrades: async () => openTrades(all) }))
    const metricsStore = new LiveMetricsStore(tradeStore, createStubPriceProvider({ fetchBatchPrices }))
    await tradeStore.loadTrades()

    await metricsStore.refreshPrices()

    expect(Object.keys(metricsStore.prices$.get())).toHaveLength(35)
    expect(metricsStore.prices$.get().T030).toBeUndefined()
    expect(metricsStore.error$.get()).toBe('market-data service timed out')
    expect(metricsStore.loading$.get()).toBe(false)
  })

  it('drops prices of symbols that are no longer active', async () => {
    let trades = openTrades(['AAPL', 'MSFT'])
    const fetchBatchPrices = vi.fn(async (chunk: string[]) =>
      Object.fromEntries(chunk.map((s) => [s, buildPriceData({ price: Decimal.from(1) })])),
    )
    const tradeStore = new TradeStore(createStubTradeRepository({ fetchTrades: async () => trades }))
    const metricsStore = new LiveMetricsStore(tradeStore, createStubPriceProvider({ fetchBatchPrices }))
    await tradeStore.loadTrades()
    await metricsStore.refreshPrices()

    trades = openTrades(['AAPL'])
    await tradeStore.loadTrades()
    await metricsStore.refreshPrices()

    expect(Object.keys(metricsStore.prices$.get())).toEqual(['AAPL'])
  })
})

describe('LiveMetricsStore re-reading', () => {
  afterEach(() => {
    vi.useRealTimers()
  })

  /** A tab whose visibility the test flips. */
  function fakeVisibility(visible = true) {
    const listeners = new Set<() => void>()
    const visibility: PageVisibility = {
      isVisible: () => visible,
      onChange: (l) => {
        listeners.add(l)
        return () => listeners.delete(l)
      },
    }
    const set = (v: boolean) => {
      visible = v
      listeners.forEach((l) => l())
    }
    return { visibility, set, listeners }
  }

  async function loaded() {
    vi.useFakeTimers()
    let price = 155
    const fetchBatchPrices = vi.fn(async () => ({
      AAPL: buildPriceData({ price: Decimal.from(price), asOf: new Date() }),
    }))
    const trades = [buildTrade({ id: 1, status: 'open', ticker: 'AAPL', entryPrice: Decimal.from(150), units: 10 })]
    const tradeStore = new TradeStore(createStubTradeRepository({ fetchTrades: async () => trades }))
    const metricsStore = new LiveMetricsStore(tradeStore, createStubPriceProvider({ fetchBatchPrices }))
    await tradeStore.loadTrades()
    await metricsStore.refreshPrices() // the page's own read on load
    return { metricsStore, fetchBatchPrices, setPrice: (p: number) => { price = p } }
  }

  it('re-reads the Quotes every 15 minutes, updating the figures and the Quote time', async () => {
    const { metricsStore, fetchBatchPrices, setPrice } = await loaded()
    const { visibility } = fakeVisibility()
    const firstAsOf = metricsStore.prices$.get().AAPL.asOf!
    metricsStore.startRereading({ visibility })

    setPrice(160)
    await vi.advanceTimersByTimeAsync(QUOTE_REREAD_INTERVAL_MS)

    expect(fetchBatchPrices).toHaveBeenCalledTimes(2)
    expect(metricsStore.metrics$.get()[1].unrealizedPnL!.toNumber()).toBeCloseTo(100)
    expect(metricsStore.prices$.get().AAPL.asOf!.getTime() - firstAsOf.getTime()).toBe(QUOTE_REREAD_INTERVAL_MS)

    metricsStore.stopRereading()
  })

  it('does not re-read while hidden, and catches up at once on becoming visible', async () => {
    const { metricsStore, fetchBatchPrices } = await loaded()
    const tab = fakeVisibility()
    metricsStore.startRereading({ visibility: tab.visibility })

    tab.set(false)
    await vi.advanceTimersByTimeAsync(2 * QUOTE_REREAD_INTERVAL_MS)
    expect(fetchBatchPrices).toHaveBeenCalledTimes(1)

    tab.set(true)
    await vi.advanceTimersByTimeAsync(0)
    expect(fetchBatchPrices).toHaveBeenCalledTimes(2)

    metricsStore.stopRereading()
  })

  it('tells its listeners after each scheduled re-read, not after a page read', async () => {
    const { metricsStore } = await loaded()
    const tab = fakeVisibility()
    const listener = vi.fn()
    const unsubscribe = metricsStore.onReread(listener)
    metricsStore.startRereading({ visibility: tab.visibility })

    await metricsStore.refreshPrices()
    expect(listener).not.toHaveBeenCalled()

    await vi.advanceTimersByTimeAsync(QUOTE_REREAD_INTERVAL_MS)
    expect(listener).toHaveBeenCalledTimes(1)

    unsubscribe()
    await vi.advanceTimersByTimeAsync(QUOTE_REREAD_INTERVAL_MS)
    expect(listener).toHaveBeenCalledTimes(1)

    metricsStore.stopRereading()
  })

  it('runs one schedule however many times it is started, and stopping ends it', async () => {
    const { metricsStore, fetchBatchPrices } = await loaded()
    const tab = fakeVisibility()
    metricsStore.startRereading({ visibility: tab.visibility })
    metricsStore.startRereading({ visibility: tab.visibility })
    expect(tab.listeners.size).toBe(1)

    await vi.advanceTimersByTimeAsync(QUOTE_REREAD_INTERVAL_MS)
    expect(fetchBatchPrices).toHaveBeenCalledTimes(2)

    metricsStore.stopRereading()
    expect(tab.listeners.size).toBe(0)
    await vi.advanceTimersByTimeAsync(2 * QUOTE_REREAD_INTERVAL_MS)
    expect(fetchBatchPrices).toHaveBeenCalledTimes(2)
  })
})
