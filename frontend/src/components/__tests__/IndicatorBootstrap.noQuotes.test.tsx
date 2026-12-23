import { afterEach, describe, it, expect, vi } from 'vitest'
import { render, waitFor } from '@testing-library/react'
import { IndicatorBootstrap } from '../IndicatorBootstrap'
import { ContainerProvider } from '../../container/ContainerContext'
import { createAppContainer } from '../../container/AppContainer'

const UNIVERSE = Array.from({ length: 40 }, (_, i) => `SYM${i}`)

const tickerDto = (symbol: string) => ({
  symbol,
  name: null,
  currency: 'USD',
  price_hint: 2,
  probability: null,
  trend_mean_growth: null,
  trend_std_deviation: null,
  bias: null,
  horizon: null,
  beta: null,
  strategy_id: null,
  instrument_type: null,
  listing_country: null,
  asset_class_override: null,
  tradingview_code: null,
  isin: null,
  description: null,
})

const series = { dates: ['2026-12-21', '2026-12-22'], close: [100, 101], adj_close: [100, 101] }

/** A backend that answers what a page load asks for, recording every request. */
function stubBackend() {
  const requests: { path: string; body: unknown }[] = []
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = new URL(String(input), 'http://app.test').pathname
    const body = init?.body ? JSON.parse(String(init.body)) : null
    requests.push({ path, body })
    const json = (data: unknown) => new Response(JSON.stringify(data), { status: 200 })
    switch (path) {
      case '/api/tickers':
        return json({ tickers: UNIVERSE.map(tickerDto), count: UNIVERSE.length })
      case '/api/trades':
        return json({ trades: [], count: 0 })
      case '/api/market-data/sync-all':
        return json({ results: {}, total_symbols: 0, successful: 0, failed: 0, skipped: 0 })
      case '/api/market-data/bulk':
        return json({
          data: Object.fromEntries((body as { symbols: string[] }).symbols.map((s) => [s, series])),
          errors: {},
        })
      case '/api/vigor':
        return json({ data: {} })
      default:
        return json({})
    }
  })
  vi.stubGlobal('fetch', fetchMock)
  return requests
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('IndicatorBootstrap on page load', () => {
  it('loads the universe from stored bars and never asks for its Quotes', async () => {
    const requests = stubBackend()
    const container = createAppContainer()

    render(
      <ContainerProvider container={container}>
        <IndicatorBootstrap />
      </ContainerProvider>,
    )

    await waitFor(() => expect(container.indicatorStore.indicators$.get()).toHaveLength(UNIVERSE.length))
    await waitFor(() => expect(requests.some((r) => r.path === '/api/vigor')).toBe(true))

    const bulk = requests.find((r) => r.path === '/api/market-data/bulk')
    expect(new Set((bulk?.body as { symbols: string[] }).symbols)).toEqual(new Set(UNIVERSE))
    expect(container.indicatorStore.indicators$.get()[0].currentPrice).toBe(101)
    expect(requests.filter((r) => r.path === '/api/tickers/prices')).toEqual([])
  })
})
