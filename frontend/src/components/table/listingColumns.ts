import { countryName } from '../../domain/basket/market'
import { exchangeOf } from '../../domain/ticker/instrumentDetails'
import type { Ticker } from '../../domain/ticker/types'
import type { ChoiceField } from './rowFilters'

/**
 * The Exchange and Market columns shared by the instrument tables (Holdings,
 * Basket members): where the instrument is listed, read from its ticker's
 * facts. Exchange is the venue (the TradingView Code's prefix), Market the
 * country (GLOSSARY.md). Each key is both the sort key and the "is one of"
 * field's key. Both are unknown while the ticker's facts haven't loaded.
 */

export const EXCHANGE_KEY = 'exchange'
export const EXCHANGE_LABEL = 'Exchange'
export const EXCHANGE_TITLE = "The venue of the listing, as TradingView names it (its TradingView Code's prefix)"

export const MARKET_KEY = 'market'
export const MARKET_LABEL = 'Market'
export const MARKET_TITLE = 'The country of the listing'

/** The instrument's Exchange (`BME`, `NASDAQ`), null without a TradingView Code. */
export function exchangeValue(ticker: Ticker | undefined): string | null {
  return exchangeOf(ticker?.tradingViewCode)
}

/** The instrument's Market as an upper-cased ISO-2 code, null when not known. */
export function marketValue(ticker: Ticker | undefined): string | null {
  return ticker?.listingCountry?.trim().toUpperCase() || null
}

const known = (value: string | null): string[] => (value === null ? [] : [value])

/** Exchange as an "is one of" field; an instrument without one never matches. */
export function exchangeField<R>(tickerOf: (row: R) => Ticker | undefined): ChoiceField<R> {
  return { key: EXCHANGE_KEY, label: EXCHANGE_LABEL, values: (row) => known(exchangeValue(tickerOf(row))) }
}

/** Market as an "is one of" field, read by country name; an unknown Market never matches. */
export function marketField<R>(tickerOf: (row: R) => Ticker | undefined): ChoiceField<R> {
  return {
    key: MARKET_KEY,
    label: MARKET_LABEL,
    values: (row) => known(marketValue(tickerOf(row))),
    labelOf: countryName,
  }
}
