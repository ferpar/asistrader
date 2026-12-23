import type { TickerPriceResponse } from '../../types/ticker'
import { parseQuoteTime } from '../shared/quoteTime'

/**
 * The price a new Trade, Transaction or strategy draft starts from (#142):
 * the instrument's stored Quote, with the time it was taken, or, when it has
 * no Quote yet, its Last Close, with that session's date (GLOSSARY: Quote,
 * Last Close). The Quote replaces the Last Close on the next lookup.
 */
export type StartingPrice =
  | {
      kind: 'quote'
      price: number
      /** When the Quote was taken; null when the source didn't say. */
      asOf: Date | null
    }
  | {
      kind: 'last_close'
      price: number
      /** The session's date, YYYY-MM-DD. */
      date: string
    }

/** The price endpoint's answer as a StartingPrice; null when it has none.
 *  An answer without `kind` (an older backend) is a Quote. */
export function mapStartingPrice(dto: TickerPriceResponse): StartingPrice | null {
  if (!dto.valid || dto.price == null) return null
  if (dto.kind === 'last_close' && dto.close_date) {
    return { kind: 'last_close', price: dto.price, date: dto.close_date }
  }
  return { kind: 'quote', price: dto.price, asOf: parseQuoteTime(dto.as_of) }
}
