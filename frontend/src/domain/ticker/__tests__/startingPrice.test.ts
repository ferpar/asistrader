import { describe, expect, it } from 'vitest'
import { mapStartingPrice } from '../startingPrice'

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
