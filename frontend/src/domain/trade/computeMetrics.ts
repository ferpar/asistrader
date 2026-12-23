import { Decimal } from '../shared/Decimal'
import type { TradeWithMetrics, PriceData, LiveMetrics } from './types'

export function computeMetrics(
  activeTrades: TradeWithMetrics[],
  prices: Record<string, PriceData>,
): Record<number, LiveMetrics> {
  const result: Record<number, LiveMetrics> = {}

  for (const trade of activeTrades) {
    const priceData = prices[trade.ticker.toUpperCase()]
    const currentPrice = priceData?.valid ? priceData.price : null

    if (currentPrice === null) {
      result[trade.id] = {
        currentPrice: null,
        quoteAsOf: null,
        distanceToSL: null,
        distanceToTP: null,
        distanceToPE: null,
        unrealizedPnL: null,
        unrealizedPnLPct: null,
      }
      continue
    }

    const priceMove = currentPrice.minus(trade.entryPrice)
    const slRange = trade.stopLoss.minus(trade.entryPrice)
    const tpRange = trade.takeProfit.minus(trade.entryPrice)
    const distanceToSL = slRange.isZero() ? Decimal.zero() : priceMove.div(slRange)
    const distanceToTP = tpRange.isZero() ? Decimal.zero() : priceMove.div(tpRange)
    const distanceToPE = currentPrice.minus(trade.entryPrice).div(trade.entryPrice)

    const units = Decimal.from(trade.units)
    const unrealizedPnL = currentPrice.minus(trade.entryPrice).times(units)
    const unrealizedPnLPct = currentPrice.minus(trade.entryPrice).div(trade.entryPrice)

    result[trade.id] = {
      currentPrice,
      quoteAsOf: priceData.asOf,
      distanceToSL,
      distanceToTP,
      distanceToPE,
      unrealizedPnL,
      unrealizedPnLPct,
    }
  }

  return result
}
