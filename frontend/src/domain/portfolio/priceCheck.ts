import type { SessionPrices } from './types'

/** How far beyond the session's low–high range a price may be before it's
 *  flagged: brokers fill a little outside Yahoo's range (extended hours,
 *  another line of the same stock). */
export const PRICE_TOLERANCE = 0.02

/** A price outside its session's range: by `deviation`, relative to the
 *  nearest bound (+1.1 is 110% above the high, -0.05 is 5% below the low). */
export interface PriceOutside {
  session: SessionPrices & { low: number; high: number }
  deviation: number
}

/**
 * Whether the price entered for a Buy or Sell on `on` lies outside its
 * session's low–high range by more than {@link PRICE_TOLERANCE}: the outside
 * verdict, or null when it doesn't (or can't be told: no session, a range
 * the market data lacks, no positive price, or a date from `today` on,
 * whose session hasn't finished).
 */
export function priceOutside(
  price: number,
  session: SessionPrices | null,
  on: Date,
  today: Date = new Date(),
): PriceOutside | null {
  if (session === null || session.low === null || session.high === null) return null
  if (!(price > 0) || startOfDay(on) >= startOfDay(today)) return null
  const { low, high } = session
  const deviation = price > high ? price / high - 1 : price < low ? price / low - 1 : 0
  if (Math.abs(deviation) <= PRICE_TOLERANCE) return null
  return { session: { ...session, low, high }, deviation }
}

/** Whether the session falls on another day than `on` (a weekend or holiday). */
export const sessionIsEarlier = (session: SessionPrices, on: Date) =>
  startOfDay(session.date) < startOfDay(on)

const startOfDay = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime()

/**
 * The whole units a Buy of `amount` (Portfolio currency) buys at `price`
 * (the instrument's currency), with `fees` (instrument currency) paid out of
 * the amount first, at `fxRate` (Portfolio currency per instrument currency
 * unit). Null when not even one unit fits or an input is missing.
 */
export function unitsForAmount(
  amount: number,
  price: number,
  fees: number,
  fxRate: number,
): number | null {
  if (!(amount > 0) || !(price > 0) || !(fxRate > 0) || !(fees >= 0)) return null
  const units = Math.floor((amount - fees * fxRate) / (price * fxRate) + 1e-9)
  return units > 0 ? units : null
}
