import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { lookUpStartingPrice, mapStartingPrice, QUOTE_RETRY_MS, type StartingPrice } from '../startingPrice'

describe('lookUpStartingPrice', () => {
  const lastClose: StartingPrice = { kind: 'last_close', price: 11.25, date: '2026-12-22' }
  const quote: StartingPrice = { kind: 'quote', price: 11.6, asOf: new Date('2026-12-23T14:50:00Z') }

  beforeEach(() => {
    vi.useFakeTimers()
  })
  afterEach(() => {
    vi.useRealTimers()
  })

  it('looks once more after a Last Close, and the Quote replaces it', async () => {
    const fetch = vi.fn().mockResolvedValueOnce(lastClose).mockResolvedValueOnce(quote)
    const onPrice = vi.fn()

    lookUpStartingPrice(fetch, 'NEW', onPrice)
    await vi.advanceTimersByTimeAsync(0)
    expect(onPrice).toHaveBeenLastCalledWith(lastClose)

    await vi.advanceTimersByTimeAsync(QUOTE_RETRY_MS)
    expect(fetch).toHaveBeenCalledTimes(2)
    expect(onPrice).toHaveBeenLastCalledWith(quote)
  })

  it('looks only once for a Quote', async () => {
    const fetch = vi.fn().mockResolvedValue(quote)
    const onPrice = vi.fn()

    lookUpStartingPrice(fetch, 'AMD', onPrice)
    await vi.advanceTimersByTimeAsync(QUOTE_RETRY_MS * 2)

    expect(fetch).toHaveBeenCalledTimes(1)
    expect(onPrice).toHaveBeenCalledWith(quote)
  })

  it('keeps the Last Close when the second look fails or finds nothing', async () => {
    const fetch = vi.fn().mockResolvedValueOnce(lastClose).mockRejectedValueOnce(new Error('down'))
    const onPrice = vi.fn()

    lookUpStartingPrice(fetch, 'NEW', onPrice)
    await vi.advanceTimersByTimeAsync(QUOTE_RETRY_MS)

    expect(onPrice).toHaveBeenCalledTimes(1)
    expect(onPrice).toHaveBeenCalledWith(lastClose)
  })

  it('answers null when the lookup fails', async () => {
    const onPrice = vi.fn()

    lookUpStartingPrice(vi.fn().mockRejectedValue(new Error('down')), 'NEW', onPrice)
    await vi.advanceTimersByTimeAsync(0)

    expect(onPrice).toHaveBeenCalledWith(null)
  })

  it('drops what is pending once cancelled', async () => {
    const fetch = vi.fn().mockResolvedValue(lastClose)
    const onPrice = vi.fn()

    const stop = lookUpStartingPrice(fetch, 'NEW', onPrice)
    await vi.advanceTimersByTimeAsync(0)
    stop()
    await vi.advanceTimersByTimeAsync(QUOTE_RETRY_MS)

    expect(fetch).toHaveBeenCalledTimes(1)
    expect(onPrice).toHaveBeenCalledTimes(1)
  })
})

describe('mapStartingPrice', () => {
  it('maps a stored Quote with the time it was taken', () => {
    expect(
      mapStartingPrice({
        symbol: 'AMD', price: 504.94, currency: 'USD', valid: true,
        kind: 'quote', as_of: '2026-12-23T14:50:00Z', close_date: null,
      }),
    ).toEqual({ kind: 'quote', price: 504.94, asOf: new Date('2026-12-23T14:50:00Z') })
  })

  it('maps an unpriced Symbol\'s Last Close with its date', () => {
    expect(
      mapStartingPrice({
        symbol: 'NEW', price: 11.25, currency: 'USD', valid: true,
        kind: 'last_close', as_of: null, close_date: '2026-12-22',
      }),
    ).toEqual({ kind: 'last_close', price: 11.25, date: '2026-12-22' })
  })

  it('is null when there is neither', () => {
    expect(
      mapStartingPrice({ symbol: 'ZZZ', price: null, currency: null, valid: false, kind: null }),
    ).toBeNull()
  })

  it('reads an answer without a kind as a Quote', () => {
    expect(mapStartingPrice({ symbol: 'AMD', price: 500, currency: 'USD', valid: true })).toEqual({
      kind: 'quote', price: 500, asOf: null,
    })
  })
})
