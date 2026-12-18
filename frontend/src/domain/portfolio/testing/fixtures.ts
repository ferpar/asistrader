import { Decimal } from '../../shared/Decimal'
import type { ClosedLot } from '../types'

/** A Closed Lot in USD; prices and Realized Gain derived from the money given. */
export function closedLot(
  sellTransactionId: number,
  ticker: string,
  buyDate: string,
  sellDate: string,
  units: number,
  cost: number,
  proceeds: number,
): ClosedLot {
  const gain = proceeds - cost
  const buy = new Date(`${buyDate}T00:00:00`)
  const sell = new Date(`${sellDate}T00:00:00`)
  return {
    sellTransactionId,
    ticker,
    currency: 'USD',
    buyDate: buy,
    sellDate: sell,
    units: Decimal.from(units),
    buyPrice: Decimal.from(cost / units),
    sellPrice: Decimal.from(proceeds / units),
    cost: Decimal.from(cost),
    proceeds: Decimal.from(proceeds),
    realizedGain: Decimal.from(proceeds).minus(Decimal.from(cost)),
    realizedGainPct: gain / cost,
    daysHeld: Math.round((sell.getTime() - buy.getTime()) / 86_400_000),
  }
}
