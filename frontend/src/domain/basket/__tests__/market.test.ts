import { describe, expect, it } from 'vitest'
import { countryName, flagOf, marketDisplay, marketLabel, marketsOf, marketTitle } from '../market'

describe('marketsOf: a Basket Market is the set of its members Markets', () => {
  it('collapses members sharing one Market into a single Market', () => {
    const markets = marketsOf(['US', 'US', 'US'])

    expect(markets).toEqual({ known: [{ code: 'US', members: 3 }], unknown: 0 })
    expect(marketDisplay(markets)).toEqual({ kind: 'single', code: 'US' })
    expect(marketLabel(markets)).toBe('US')
  })

  it('lists several Markets, most members first, then by code', () => {
    const markets = marketsOf(['FR', 'US', 'DE', 'US'])

    expect(markets.known).toEqual([
      { code: 'US', members: 2 },
      { code: 'DE', members: 1 },
      { code: 'FR', members: 1 },
    ])
    expect(marketDisplay(markets)).toEqual({ kind: 'flags', codes: ['US', 'DE', 'FR'] })
    expect(marketLabel(markets)).toBe('US, DE, FR')
  })

  it('is Mixed above 3 Markets', () => {
    const markets = marketsOf(['US', 'DE', 'FR', 'ES'])

    expect(marketDisplay(markets)).toEqual({ kind: 'mixed', codes: ['DE', 'ES', 'FR', 'US'] })
    expect(marketLabel(markets)).toBe('Mixed')
  })

  it('leaves members with an unknown Market out of the set, but counts them', () => {
    const markets = marketsOf(['ES', null, undefined, '', 'es'])

    expect(markets).toEqual({ known: [{ code: 'ES', members: 2 }], unknown: 3 })
    expect(marketDisplay(markets)).toEqual({ kind: 'single', code: 'ES' })
  })

  it('has no Market when no member has a known one (or there are no members)', () => {
    for (const markets of [marketsOf([null, null]), marketsOf([])]) {
      expect(marketDisplay(markets)).toEqual({ kind: 'none' })
      expect(marketLabel(markets)).toBeNull()
    }
  })
})

describe('marketTitle: the full list on hover', () => {
  it('names every Market with its member count, and the unknown ones', () => {
    const title = marketTitle(marketsOf(['US', 'US', 'ES', 'DE', 'FR', null]))

    expect(title).toBe(
      'United States (US) ×2, Germany (DE) ×1, Spain (ES) ×1, France (FR) ×1; 1 member with unknown Market',
    )
  })

  it('names a single Market without counts for a lone instrument', () => {
    expect(marketTitle(marketsOf(['US']))).toBe('United States (US)')
  })

  it('says when the Market is unknown', () => {
    expect(marketTitle(marketsOf([null]))).toBe('Unknown Market')
    expect(marketTitle(marketsOf([]))).toBe('No members')
  })
})

describe('flags and names', () => {
  it('turns an ISO-2 code into its flag', () => {
    expect(flagOf('US')).toBe('🇺🇸')
    expect(flagOf('es')).toBe('🇪🇸')
  })

  it('has no flag for something that is not a two-letter code', () => {
    expect(flagOf('USA')).toBe('')
    expect(flagOf('1A')).toBe('')
  })

  it('names a country, falling back to the code', () => {
    expect(countryName('DE')).toBe('Germany')
    expect(countryName('ZZZ')).toBe('ZZZ')
  })
})
