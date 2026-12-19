import { describe, expect, it } from 'vitest'
import {
  detailsOf,
  exchangeOf,
  marketLabel,
  matchesInstrument,
  NO_DETAILS,
  tradingViewChartUrl,
} from '../instrumentDetails'
import { mapTicker } from '../mappers'
import type { TickerDTO } from '../../../types/ticker'

const SAN = {
  symbol: 'SAN.MC',
  name: 'Banco Santander',
  isin: 'ES0113900J37',
  tradingViewCode: 'BME:SAN',
}

describe('matchesInstrument (ticker search)', () => {
  it.each([
    ['san.mc', 'symbol'],
    ['santander', 'name'],
    ['ES0113900J37', 'ISIN'],
    ['es0113900j37', 'ISIN, any case'],
    ['BME:SAN', 'TradingView Code'],
    ['bme:', 'part of the TradingView Code'],
  ])('finds the instrument by %s (%s)', (search) => {
    expect(matchesInstrument(search, SAN)).toBe(true)
  })

  it('does not match what none of them contain', () => {
    expect(matchesInstrument('US0378331005', SAN)).toBe(false)
  })

  it('matches by symbol and name alone when the identifiers are unknown', () => {
    const bare = { symbol: 'XYZ', name: null, isin: null, tradingViewCode: null }
    expect(matchesInstrument('xy', bare)).toBe(true)
    expect(matchesInstrument('BME', bare)).toBe(false)
  })

  it('matches everything on a blank search', () => {
    expect(matchesInstrument('  ', SAN)).toBe(true)
  })
})

describe('exchangeOf', () => {
  it("reads the Exchange from the TradingView Code's prefix", () => {
    expect(exchangeOf('BME:SAN')).toBe('BME')
    expect(exchangeOf('NYSE:BRK.B')).toBe('NYSE')
    expect(exchangeOf('xetr:SAP')).toBe('XETR')
  })

  it('is blank without a code, or when the code names no venue', () => {
    expect(exchangeOf(null)).toBeNull()
    expect(exchangeOf(undefined)).toBeNull()
    expect(exchangeOf('')).toBeNull()
    expect(exchangeOf('SAN')).toBeNull()
    expect(exchangeOf(':SAN')).toBeNull()
  })
})

describe('tradingViewChartUrl', () => {
  it("opens TradingView's chart of the code", () => {
    expect(tradingViewChartUrl('BME:SAN')).toBe('https://www.tradingview.com/chart/?symbol=BME:SAN')
    expect(tradingViewChartUrl('NYSE:BRK.B')).toBe('https://www.tradingview.com/chart/?symbol=NYSE:BRK.B')
  })

  it('escapes what would break the query', () => {
    expect(tradingViewChartUrl('A&B:C D')).toBe('https://www.tradingview.com/chart/?symbol=A%26B:C%20D')
  })
})

describe('detailsOf', () => {
  it("reads a ticker's facts, its listing country as its Market", () => {
    expect(
      detailsOf({ description: 'A bank.', isin: 'ES0113900J37', tradingViewCode: 'BME:SAN', listingCountry: 'ES' }),
    ).toEqual({ description: 'A bank.', market: 'ES', isin: 'ES0113900J37', tradingViewCode: 'BME:SAN' })
  })

  it('has no facts for an instrument that is not known', () => {
    expect(detailsOf(undefined)).toEqual(NO_DETAILS)
  })

  it('has no Market for what does not keep one (a Benchmark)', () => {
    expect(detailsOf({ description: null, isin: null, tradingViewCode: 'BME:IBC' }).market).toBeNull()
  })
})

describe('marketLabel', () => {
  it('names the country, with its code', () => {
    expect(marketLabel('ES')).toBe('Spain (ES)')
    expect(marketLabel('us')).toBe('United States (US)')
  })

  it('keeps a code it cannot name as it is', () => {
    expect(marketLabel('XX')).toBe('XX')
    expect(marketLabel('1')).toBe('1')
  })
})

describe('mapTicker', () => {
  const dto: TickerDTO = {
    symbol: 'SAN.MC',
    name: 'Banco Santander',
    currency: 'EUR',
    price_hint: 3,
    probability: null,
    trend_mean_growth: null,
    trend_std_deviation: null,
    bias: null,
    horizon: null,
    beta: null,
    strategy_id: null,
    instrument_type: 'stock',
    listing_country: 'ES',
    asset_class_override: null,
    tradingview_code: 'BME:SAN',
    isin: 'ES0113900J37',
    description: 'A bank.',
  }

  it('maps the TradingView Code, ISIN and description', () => {
    const ticker = mapTicker(dto)
    expect([ticker.tradingViewCode, ticker.isin, ticker.description]).toEqual([
      'BME:SAN',
      'ES0113900J37',
      'A bank.',
    ])
  })

  it('leaves them null when the API does not send them', () => {
    const { tradingview_code: _t, isin: _i, description: _d, ...older } = dto
    const ticker = mapTicker(older as TickerDTO)
    expect([ticker.tradingViewCode, ticker.isin, ticker.description]).toEqual([null, null, null])
  })
})
