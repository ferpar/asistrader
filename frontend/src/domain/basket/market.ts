/**
 * Market (GLOSSARY.md): the country of an instrument's listing, as an ISO-2
 * code. A Basket's Market is the set of its members' Markets; a benchmark's
 * is its own. Shown as one flag with the code when there is one Market, up
 * to `MAX_MARKET_FLAGS` flags when they differ, and "Mixed" above that, with
 * the full list on hover.
 */

/** One Market of a set, with how many members are listed there. */
export interface MarketCount {
  code: string
  members: number
}

/** A set of Markets: the known ones, most members first, and the members whose Market is unknown. */
export interface Markets {
  known: MarketCount[]
  unknown: number
}

/** More Markets than this read as "Mixed". */
export const MAX_MARKET_FLAGS = 3

export type MarketDisplay =
  | { kind: 'none' }
  | { kind: 'single'; code: string }
  | { kind: 'flags'; codes: string[] }
  | { kind: 'mixed'; codes: string[] }

/**
 * The set of Markets of these members' Markets (one entry per member; null,
 * undefined or blank when unknown). Codes are upper-cased; known Markets
 * come most members first, ties by code.
 */
export function marketsOf(memberMarkets: readonly (string | null | undefined)[]): Markets {
  const counts = new Map<string, number>()
  let unknown = 0
  for (const market of memberMarkets) {
    const code = market?.trim().toUpperCase()
    if (!code) {
      unknown += 1
      continue
    }
    counts.set(code, (counts.get(code) ?? 0) + 1)
  }
  const known = [...counts]
    .map(([code, members]) => ({ code, members }))
    .sort((a, b) => b.members - a.members || a.code.localeCompare(b.code))
  return { known, unknown }
}

/** How the Market column shows a set of Markets. */
export function marketDisplay(markets: Markets): MarketDisplay {
  const codes = markets.known.map((m) => m.code)
  if (codes.length === 0) return { kind: 'none' }
  if (codes.length === 1) return { kind: 'single', code: codes[0] }
  if (codes.length <= MAX_MARKET_FLAGS) return { kind: 'flags', codes }
  return { kind: 'mixed', codes }
}

/** The Market column's text, to sort and search by: "US", "US, DE, FR", "Mixed"; null when unknown. */
export function marketLabel(markets: Markets): string | null {
  const display = marketDisplay(markets)
  switch (display.kind) {
    case 'none':
      return null
    case 'single':
      return display.code
    case 'flags':
      return display.codes.join(', ')
    case 'mixed':
      return 'Mixed'
  }
}

/**
 * The full list, for the hover: "United States (US) ×2, Spain (ES) ×1; 1
 * member with unknown Market". Counts are left out for a lone instrument.
 */
export function marketTitle(markets: Markets): string {
  const total = markets.known.reduce((n, m) => n + m.members, 0) + markets.unknown
  if (total === 0) return 'No members'
  if (markets.known.length === 0) return 'Unknown Market'
  const named = markets.known
    .map((m) => `${countryName(m.code)} (${m.code})${total > 1 ? ` ×${m.members}` : ''}`)
    .join(', ')
  if (markets.unknown === 0) return named
  const unknown = `${markets.unknown} member${markets.unknown === 1 ? '' : 's'} with unknown Market`
  return `${named}; ${unknown}`
}

const REGIONAL_INDICATOR_A = 0x1f1e6

/** The flag emoji of an ISO-2 code ("US" → 🇺🇸), or "" when it isn't one. */
export function flagOf(code: string): string {
  const upper = code.toUpperCase()
  if (!/^[A-Z]{2}$/.test(upper)) return ''
  return String.fromCodePoint(...[...upper].map((c) => REGIONAL_INDICATOR_A + c.charCodeAt(0) - 65))
}

let regionNames: Intl.DisplayNames | null | undefined

/** The English name of an ISO-2 country ("DE" → "Germany"), or the code itself when unknown. */
export function countryName(code: string): string {
  if (regionNames === undefined) {
    try {
      regionNames = new Intl.DisplayNames(['en'], { type: 'region' })
    } catch {
      regionNames = null
    }
  }
  try {
    return regionNames?.of(code.toUpperCase()) ?? code
  } catch {
    // not a valid region code
    return code
  }
}
