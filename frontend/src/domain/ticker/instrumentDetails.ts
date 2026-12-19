import { matchesText } from '../radar/filterSort'
import { countryName } from '../basket/market'

/**
 * What the ⓘ popover tells about an instrument or a Benchmark, and the
 * identifiers a text search matches besides its symbol and name (GLOSSARY.md:
 * ISIN, TradingView Code, Market). Every fact is null while the market
 * doesn't say.
 */
export interface InstrumentDetails {
  description: string | null
  /** Its Market: ISO-2 country of the listing. */
  market: string | null
  isin: string | null
  /** The listing's TradingView Code (`EXCHANGE:SYMBOL`). */
  tradingViewCode: string | null
}

export const NO_DETAILS: InstrumentDetails = {
  description: null,
  market: null,
  isin: null,
  tradingViewCode: null,
}

interface HasFacts {
  description: string | null
  isin: string | null
  tradingViewCode: string | null
  listingCountry?: string | null
}

/** The popover's facts of a ticker or Benchmark (none when it isn't known). */
export function detailsOf(instrument: HasFacts | undefined): InstrumentDetails {
  if (!instrument) return NO_DETAILS
  return {
    description: instrument.description,
    market: instrument.listingCountry ?? null,
    isin: instrument.isin,
    tradingViewCode: instrument.tradingViewCode,
  }
}

/** The identifiers a table filter or ticker search matches, besides symbol and name. */
export function identifiersOf(
  instrument: Pick<HasFacts, 'isin' | 'tradingViewCode'> | undefined,
): (string | null)[] {
  return instrument ? [instrument.isin, instrument.tradingViewCode] : []
}

/**
 * Whether a ticker search matches the instrument: by symbol, name, ISIN or
 * TradingView Code, case-insensitively (a blank search matches everything).
 */
export function matchesInstrument(
  search: string,
  instrument: { symbol: string; name: string | null } & Pick<HasFacts, 'isin' | 'tradingViewCode'>,
): boolean {
  return matchesText(search, [instrument.symbol, instrument.name, ...identifiersOf(instrument)])
}

/**
 * The Exchange of a listing (GLOSSARY.md): its venue as TradingView names it,
 * i.e. the TradingView Code's prefix (`BME:SAN` → `BME`). Nothing is stored
 * for it; null when there is no code, or the code names no venue.
 */
export function exchangeOf(tradingViewCode: string | null | undefined): string | null {
  const colon = tradingViewCode?.indexOf(':') ?? -1
  if (!tradingViewCode || colon < 0) return null
  return tradingViewCode.slice(0, colon).trim().toUpperCase() || null
}

/** TradingView's chart of the listing with this TradingView Code. */
export function tradingViewChartUrl(code: string): string {
  // The code's colon stays as is: TradingView's own links write it that way.
  return `https://www.tradingview.com/chart/?symbol=${encodeURIComponent(code).replace(/%3A/gi, ':')}`
}

/** A Market as read: "Spain (ES)", or just the code when its name isn't known. */
export function marketLabel(code: string): string {
  const upper = code.toUpperCase()
  const name = countryName(upper)
  return name.toUpperCase() !== upper ? `${name} (${upper})` : upper
}
