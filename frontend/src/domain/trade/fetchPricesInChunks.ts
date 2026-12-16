import type { IPriceProvider } from './ITradeRepository'
import type { PriceData } from './types'

/**
 * Symbols per request. Matches the chunk the backend (and Tickbase) fetches
 * from Yahoo in one go, so each request is one upstream download.
 */
export const PRICE_CHUNK_SIZE = 30

/**
 * Requests in flight at once. One: the backend (Tickbase or the Yahoo
 * adapter) runs one Yahoo download per chunk, and two at once slow each other
 * down about threefold (measured in production: a chunk of 30 took ~3.5 s
 * alone, 9-30 s with a second running; 277 symbols took 28 s one at a time,
 * 91 s two at a time).
 */
export const PRICE_CHUNK_CONCURRENCY = 1

export interface ChunkedPricesResult {
  /** Chunks that failed, out of `chunks`. */
  failed: number
  chunks: number
  /** The first failure's message, if any chunk failed. */
  error: string | null
}

/**
 * Fetch quotes for `symbols` in chunks, handing each chunk's prices to
 * `onChunk` as soon as it arrives.
 *
 * A batch of a few hundred symbols takes ~35 s upstream: longer than any
 * request may take. Chunks of `PRICE_CHUNK_SIZE` answer in a few seconds
 * each, so the first prices show almost at once and the rest fill in. A
 * failed chunk doesn't stop the others; the result says how many failed.
 */
export async function fetchPricesInChunks(
  provider: IPriceProvider,
  symbols: string[],
  onChunk: (prices: Record<string, PriceData>) => void,
  { chunkSize = PRICE_CHUNK_SIZE, concurrency = PRICE_CHUNK_CONCURRENCY } = {},
): Promise<ChunkedPricesResult> {
  const chunks: string[][] = []
  for (let i = 0; i < symbols.length; i += chunkSize) chunks.push(symbols.slice(i, i + chunkSize))

  let next = 0
  let failed = 0
  let error: string | null = null

  const worker = async () => {
    while (next < chunks.length) {
      const chunk = chunks[next++]
      try {
        onChunk(await provider.fetchBatchPrices(chunk))
      } catch (err) {
        failed++
        error ??= err instanceof Error ? err.message : 'Failed to fetch prices'
      }
    }
  }

  await Promise.all(Array.from({ length: Math.min(concurrency, chunks.length) }, worker))
  return { failed, chunks: chunks.length, error }
}
