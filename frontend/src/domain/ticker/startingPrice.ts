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

/** A StartingPrice from the wire's kind, price, Quote time (ISO 8601, UTC)
 *  and Last Close date; null for a Last Close without its date. */
export function startingPriceOf(
  kind: StartingPrice['kind'],
  price: number,
  asOf: string | null | undefined,
  date: string | null | undefined,
): StartingPrice | null {
  if (kind === 'last_close') return date ? { kind, price, date } : null
  return { kind, price, asOf: parseQuoteTime(asOf) }
}

/** The price endpoint's answer as a StartingPrice; null when it has none.
 *  An answer without `kind` (an older backend) is a Quote. */
export function mapStartingPrice(dto: TickerPriceResponse): StartingPrice | null {
  if (!dto.valid || dto.price == null) return null
  return startingPriceOf(dto.kind ?? 'quote', dto.price, dto.as_of, dto.close_date)
}

/** How long after a Last Close a form looks again: an unpriced Symbol's
 *  first Quote is queued when it's asked for and arrives within seconds. */
export const QUOTE_RETRY_MS = 10_000

/**
 * Look up the price a form starts from, handing each answer to `onPrice`
 * (null when there's none or the lookup fails). A Last Close is looked up
 * once more after `QUOTE_RETRY_MS`, so the Quote replaces it when it has
 * arrived. Returns a function that drops whatever is still pending.
 */
export function lookUpStartingPrice(
  fetchStartingPrice: (symbol: string) => Promise<StartingPrice | null>,
  symbol: string,
  onPrice: (price: StartingPrice | null) => void,
): () => void {
  let cancelled = false
  let retry: ReturnType<typeof setTimeout> | undefined
  fetchStartingPrice(symbol)
    .catch(() => null)
    .then((price) => {
      if (cancelled) return
      onPrice(price)
      if (price?.kind !== 'last_close') return
      retry = setTimeout(() => {
        // A failed second look keeps the Last Close already shown.
        fetchStartingPrice(symbol)
          .then((next) => {
            if (!cancelled && next !== null) onPrice(next)
          })
          .catch(() => {})
      }, QUOTE_RETRY_MS)
    })
  return () => {
    cancelled = true
    clearTimeout(retry)
  }
}
