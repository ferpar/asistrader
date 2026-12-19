import type { TickerIndicators } from '../radar/types'
import type { Markets } from './market'
import type { InstrumentDetails } from '../ticker/instrumentDetails'
import type { Vigor } from '../vigor/types'

/** Curated: ours, visible to everyone, read-only. Personal: one user's own. */
export type BasketKind = 'curated' | 'personal'

export type BasketStyleKey = 'growth' | 'defensive' | 'cyclical' | 'commodities' | 'financial'

/**
 * The economic behaviour a Basket bets on (GLOSSARY.md), one of a fixed five
 * the backend defines: its driver (what moves it) and sensitivities (what it
 * reacts to) belong to the Style, not to a Basket.
 */
export interface BasketStyle {
  key: BasketStyleKey
  name: string
  driver: string
  sensitivities: string[]
}

export interface Basket {
  id: number
  kind: BasketKind
  name: string
  description: string | null
  slug: string | null
  /** Null when the Basket has no Style. */
  style: BasketStyle | null
  members: string[]
  /** Each member's Market (ISO-2 listing country), null while unknown. */
  memberMarkets: Record<string, string | null>
}

/**
 * A row of the Baskets ranking: a Basket (with its description and Style), or
 * a benchmark shown for reference (with its instrument facts; benchmarks
 * have no Style). `markets` is a
 * Basket's Market (the set of its members') or a benchmark's own. `vigor` is
 * the row's Vigor (on the Basket Index, or the benchmark's closes), undefined
 * until scored.
 */
export type RankingRow =
  | {
      kind: BasketKind
      id: number
      name: string
      memberCount: number
      markets: Markets
      indicators: TickerIndicators
      description: string | null
      style: BasketStyle | null
      vigor?: Vigor
    }
  | {
      kind: 'benchmark'
      id: string
      name: string
      memberCount: null
      markets: Markets
      indicators: TickerIndicators
      details: InstrumentDetails
      vigor?: Vigor
    }

/**
 * One entry of a Basket import, as the backend resolved it. `ok` will be
 * added; `duplicate` is skipped (already a member, or listed earlier);
 * `unknown` and `ambiguous` refuse the whole import. `symbol`, `name` and
 * `market` describe the listing it resolved to; `isNew` marks an instrument
 * AsisTrader doesn't store yet (created with its history on import);
 * `candidates` are an ambiguous entry's listings.
 */
export interface BasketImportEntry {
  input: string
  status: 'ok' | 'duplicate' | 'unknown' | 'ambiguous'
  symbol: string | null
  name: string | null
  market: string | null
  isNew: boolean
  candidates: string[]
  reason: string | null
}

/** What an import would do; it can go ahead when `blocked` is 0. */
export interface BasketImportPreview {
  entries: BasketImportEntry[]
  toAdd: number
  skipped: number
  blocked: number
}

/** What an import did: `basket` is null when an unresolved entry refused it (nothing written). */
export interface BasketImportOutcome {
  entries: BasketImportEntry[]
  added: number
  skipped: number
  blocked: number
  basket: Basket | null
}

/** A Basket member, with the user's Portfolios whose current Holdings include it. */
export interface BasketMember {
  symbol: string
  name: string | null
  heldIn: { id: number; name: string }[]
}
