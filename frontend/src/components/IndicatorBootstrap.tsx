import { useEffect, useMemo } from 'react'
import { observer } from '@legendapp/state/react'
import { useTickerStore, useTradeStore, useIndicatorStore, useVigorStore } from '../container/ContainerContext'
import { computeUniverse, universeKey } from '../domain/radar/IndicatorStore'

/**
 * Eagerly loads the shared ticker indicators, then their Vigor, for the whole universe — every
 * ticker in the DB ∪ traded tickers — from a common ancestor, so the Radar,
 * Screening, and Drivers pages all read a complete, page-independent set. The
 * per-user watchlist no longer gates this (it's a display-only favorites filter
 * now); the trades union just guards against a traded symbol that somehow isn't
 * in the ticker list. Mounted only in the authenticated tree. Renders nothing.
 *
 * It loads again only when the universe's symbols change: pages reload tickers
 * and trades on mount, and each reload is a new array holding the same symbols,
 * which would otherwise sync and fetch the whole universe once more.
 *
 * Nothing here asks for Quotes: Radar shows each instrument's Last Close from
 * the stored bars (ADR 0010).
 */
export const IndicatorBootstrap = observer(function IndicatorBootstrap() {
  const tickerStore = useTickerStore()
  const tradeStore = useTradeStore()
  const indicatorStore = useIndicatorStore()
  const vigorStore = useVigorStore()

  const tickers = tickerStore.tickers$.get()
  const trades = tradeStore.trades$.get()

  useEffect(() => {
    tickerStore.loadTickers()
  }, [tickerStore])

  useEffect(() => {
    tradeStore.loadTrades()
  }, [tradeStore])

  const key = universeKey(computeUniverse(tickers.map((t) => t.symbol), trades))
  const universe = useMemo(() => (key ? key.split(',') : []), [key])

  // Vigor reads the stored bars, so it loads once the indicator load has synced them.
  useEffect(() => {
    void indicatorStore.load(universe).then(() => vigorStore.load(universe))
  }, [universe, indicatorStore, vigorStore])

  return null
})
