import { describe, it, expect, vi } from 'vitest'
import { act, render, waitFor } from '@testing-library/react'
import { observable } from '@legendapp/state'
import { IndicatorBootstrap } from '../IndicatorBootstrap'
import { ContainerProvider } from '../../container/ContainerContext'
import type { AppContainer } from '../../container/types'

type TradeRow = { ticker: string; status: string }

function setup(symbols: string[]) {
  const tickers$ = observable(symbols.map((symbol) => ({ symbol })))
  const trades$ = observable<TradeRow[]>([])
  const order: string[] = []
  const load = vi.fn(async () => {
    order.push('indicators')
  })
  const loadVigor = vi.fn(async () => {
    order.push('vigor')
  })
  const container = {
    tickerStore: { tickers$, loadTickers: vi.fn(async () => {}) },
    tradeStore: { trades$, loadTrades: vi.fn(async () => {}) },
    indicatorStore: { load },
    vigorStore: { load: loadVigor },
  } as unknown as AppContainer
  render(
    <ContainerProvider container={container}>
      <IndicatorBootstrap />
    </ContainerProvider>,
  )
  return { tickers$, trades$, load, loadVigor, order }
}

describe('IndicatorBootstrap', () => {
  it('loads the universe once while reloads bring back the same symbols', () => {
    const { tickers$, trades$, load } = setup(['AAA', 'BBB'])

    act(() => trades$.set([{ ticker: 'AAA', status: 'open' }]))
    act(() => trades$.set([{ ticker: 'AAA', status: 'open' }]))
    act(() => tickers$.set([{ symbol: 'BBB' }, { symbol: 'AAA' }]))

    expect(load).toHaveBeenCalledTimes(1)
    expect(load).toHaveBeenLastCalledWith(['AAA', 'BBB'])
  })

  it('loads again when a traded symbol joins the universe', () => {
    const { trades$, load } = setup(['AAA'])

    act(() => trades$.set([{ ticker: 'ZZZ', status: 'open' }]))

    expect(load).toHaveBeenCalledTimes(2)
    expect(load).toHaveBeenLastCalledWith(['AAA', 'ZZZ'])
  })

  it('loads the universe Vigor once its indicators have loaded', async () => {
    const { loadVigor, order } = setup(['AAA', 'BBB'])

    await waitFor(() => expect(loadVigor).toHaveBeenCalledWith(['AAA', 'BBB']))
    expect(order).toEqual(['indicators', 'vigor'])
  })
})
