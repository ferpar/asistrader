import { describe, expect, it, vi, beforeEach } from 'vitest'
import { act, renderHook, waitFor } from '@testing-library/react'
import type { StartingPrice } from '../src/domain/ticker/startingPrice'
import { useTradeCreation } from '../src/hooks/useTradeCreation'

// The Trade form starts from the stored Quote, else the Last Close (#142).
const stores = vi.hoisted(() => {
  const state = { fetchStartingPrice: vi.fn(), fetchStrategies: vi.fn(), draftTrade: vi.fn() }
  const observable = <T,>(value: T) => ({ get: () => value })
  return {
    state,
    tickerStore: {
      loadTickers: async () => {},
      tickers$: observable([{ symbol: 'NEW', currency: 'USD', priceHint: 2 }]),
      fetchStartingPrice: (symbol: string) => state.fetchStartingPrice(symbol),
    },
    strategyRepo: {
      fetchStrategies: () => state.fetchStrategies(),
      draftTrade: (id: number, req: unknown) => state.draftTrade(id, req),
    },
    tradeStore: {},
    fundStore: { baseCurrency$: observable('USD'), balance$: observable(null) },
    fxStore: {
      ensureLoaded: () => {},
      loading$: observable(false),
      loaded$: observable(true),
      convert: () => {
        throw new Error('no FX in this test')
      },
    },
  }
})

vi.mock('../src/container/ContainerContext', () => ({
  useTradeStore: () => stores.tradeStore,
  useStrategyRepo: () => stores.strategyRepo,
  useTickerStore: () => stores.tickerStore,
  useFundStore: () => stores.fundStore,
  useFxStore: () => stores.fxStore,
}))

describe('useTradeCreation starting price', () => {
  beforeEach(() => {
    stores.state.fetchStartingPrice.mockReset()
    stores.state.fetchStrategies.mockReset().mockResolvedValue([])
    stores.state.draftTrade.mockReset()
  })

  it("starts from the ticker's Quote", async () => {
    const quote: StartingPrice = { kind: 'quote', price: 11.6, asOf: new Date('2026-12-23T14:50:00Z') }
    stores.state.fetchStartingPrice.mockResolvedValue(quote)

    const { result } = renderHook(() => useTradeCreation('NEW'))

    await waitFor(() => expect(result.current.startingPrice).toEqual(quote))
    expect(stores.state.fetchStartingPrice).toHaveBeenCalledWith('NEW')
    expect(result.current.currentPrice).toBe(11.6)
  })

  it('falls back to the Last Close, with its date, for an unpriced ticker', async () => {
    const lastClose: StartingPrice = { kind: 'last_close', price: 11.25, date: '2026-12-22' }
    stores.state.fetchStartingPrice.mockResolvedValue(lastClose)

    const { result } = renderHook(() => useTradeCreation('NEW'))

    await waitFor(() => expect(result.current.startingPrice).toEqual(lastClose))
    expect(result.current.currentPrice).toBe(11.25)
    expect(result.current.loadingPrice).toBe(false)
  })

  it('starts from nothing when the lookup fails', async () => {
    stores.state.fetchStartingPrice.mockRejectedValue(new Error('down'))

    const { result } = renderHook(() => useTradeCreation('NEW'))

    await waitFor(() => expect(stores.state.fetchStartingPrice).toHaveBeenCalled())
    await waitFor(() => expect(result.current.loadingPrice).toBe(false))
    expect(result.current.startingPrice).toBeNull()
  })

  it("redrafts a Last Close draft once the form's price is the Quote", async () => {
    stores.state.fetchStrategies.mockResolvedValue([{ id: 7, name: 'HED', automated: true }])
    stores.state.fetchStartingPrice.mockResolvedValue({ kind: 'quote', price: 11.6, asOf: null })
    const draft = (anchor: StartingPrice) => ({
      confident: true, reason: null, breakevenWinRate: 0.4, fillRate: 0.8, ticker: 'NEW',
      lastBarDate: '2026-12-22', referencePrice: anchor.price, anchor, speed: 0.01,
      engineLabel: null, engineDescription: null, presets: [], candidates: [],
    })
    stores.state.draftTrade
      .mockResolvedValueOnce(draft({ kind: 'last_close', price: 11.25, date: '2026-12-22' }))
      .mockResolvedValue(draft({ kind: 'quote', price: 11.6, asOf: null }))

    const { result } = renderHook(() => useTradeCreation('NEW'))
    await waitFor(() => expect(result.current.strategies).toHaveLength(1))
    act(() => {
      result.current.handleChange({ target: { name: 'strategy_id', value: '7' } } as never)
    })

    await waitFor(() => expect(result.current.draftResult?.anchor?.kind).toBe('quote'))
    expect(stores.state.draftTrade).toHaveBeenCalledTimes(2)
  })
})
