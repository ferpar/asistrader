import { describe, it, expect, vi } from 'vitest'
import { Decimal } from '../../shared/Decimal'
import { fetchPricesInChunks } from '../fetchPricesInChunks'
import { createStubPriceProvider } from '../testing/stubs'
import { buildPriceData } from '../testing/fixtures'
import type { PriceData } from '../types'

const symbols = (n: number) => Array.from({ length: n }, (_, i) => `S${i}`)
const priced = (chunk: string[]) =>
  Object.fromEntries(chunk.map((s) => [s, buildPriceData({ price: Decimal.from(1) })]))

describe('fetchPricesInChunks', () => {
  it('splits the symbols into chunks and hands each one over as it arrives', async () => {
    const fetchBatchPrices = vi.fn(async (chunk: string[]) => priced(chunk))
    const seen: string[][] = []

    const result = await fetchPricesInChunks(
      createStubPriceProvider({ fetchBatchPrices }),
      symbols(65),
      (prices) => seen.push(Object.keys(prices)),
      { chunkSize: 30 },
    )

    expect(fetchBatchPrices.mock.calls.map(([chunk]) => chunk.length)).toEqual([30, 30, 5])
    expect(seen.flat().sort()).toEqual(symbols(65).sort())
    expect(result).toEqual({ failed: 0, chunks: 3, error: null })
  })

  it('keeps no more than `concurrency` requests in flight', async () => {
    let inFlight = 0
    let peak = 0
    const fetchBatchPrices = async (chunk: string[]) => {
      peak = Math.max(peak, ++inFlight)
      await new Promise((r) => setTimeout(r, 1))
      inFlight--
      return priced(chunk)
    }

    await fetchPricesInChunks(createStubPriceProvider({ fetchBatchPrices }), symbols(100), () => {}, {
      chunkSize: 10,
      concurrency: 2,
    })

    expect(peak).toBe(2)
  })

  it('asks for one chunk at a time by default', async () => {
    let inFlight = 0
    let peak = 0
    const fetchBatchPrices = async (chunk: string[]) => {
      peak = Math.max(peak, ++inFlight)
      await new Promise((r) => setTimeout(r, 1))
      inFlight--
      return priced(chunk)
    }

    await fetchPricesInChunks(createStubPriceProvider({ fetchBatchPrices }), symbols(100), () => {})

    expect(peak).toBe(1)
  })

  it('delivers the first chunk before the slow ones finish', async () => {
    const releases: (() => void)[] = []
    const fetchBatchPrices = (chunk: string[]) =>
      new Promise<Record<string, PriceData>>((resolve) => releases.push(() => resolve(priced(chunk))))
    const seen: string[] = []

    const done = fetchPricesInChunks(
      createStubPriceProvider({ fetchBatchPrices }),
      symbols(4),
      (prices) => seen.push(...Object.keys(prices)),
      { chunkSize: 2, concurrency: 2 },
    )
    await Promise.resolve()
    releases[0]()
    await new Promise((r) => setTimeout(r, 0))

    expect(seen).toEqual(['S0', 'S1'])
    releases[1]()
    await done
    expect(seen).toEqual(['S0', 'S1', 'S2', 'S3'])
  })

  it('carries on past a failed chunk and reports it', async () => {
    const fetchBatchPrices = vi.fn(async (chunk: string[]) => {
      if (chunk.includes('S2')) throw new Error('timed out')
      return priced(chunk)
    })
    const seen: string[] = []

    const result = await fetchPricesInChunks(
      createStubPriceProvider({ fetchBatchPrices }),
      symbols(6),
      (prices) => seen.push(...Object.keys(prices)),
      { chunkSize: 2 },
    )

    expect(seen.sort()).toEqual(['S0', 'S1', 'S4', 'S5'])
    expect(result).toEqual({ failed: 1, chunks: 3, error: 'timed out' })
  })

  it('makes no request for no symbols', async () => {
    const fetchBatchPrices = vi.fn()
    const result = await fetchPricesInChunks(createStubPriceProvider({ fetchBatchPrices }), [], () => {})
    expect(fetchBatchPrices).not.toHaveBeenCalled()
    expect(result).toEqual({ failed: 0, chunks: 0, error: null })
  })
})
