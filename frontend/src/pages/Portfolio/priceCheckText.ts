import type { PriceOutside } from '../../domain/portfolio/priceCheck'
import { fmtDate } from './format'

/** "110% above AMD's range on 2026-01-30 (234.55–245.24)": how far outside
 *  its session's range a price is, for the form's warning and the list's flag. */
export function describeOutside(
  outside: PriceOutside,
  symbol: string,
  fmt: (value: number) => string = String,
): string {
  const pct = Math.round(Math.abs(outside.deviation) * 100)
  const side = outside.deviation > 0 ? 'above' : 'below'
  const { session } = outside
  return `${pct}% ${side} ${symbol}'s range on ${fmtDate(session.date)} (${fmt(session.low)}–${fmt(session.high)})`
}
