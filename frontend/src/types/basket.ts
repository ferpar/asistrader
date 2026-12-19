import type { CloseSeriesDTO } from './radar'

export type BasketKindDTO = 'curated' | 'personal'

export type BasketStyleKeyDTO = 'growth' | 'defensive' | 'cyclical' | 'commodities' | 'financial'

/** A Style with its driver and sensitivities (the same for every Basket that carries it). */
export interface BasketStyleDTO {
  key: BasketStyleKeyDTO
  name: string
  driver: string
  sensitivities: string[]
}

export interface BasketStyleListResponse {
  styles: BasketStyleDTO[]
}

export interface BasketDTO {
  id: number
  kind: BasketKindDTO
  name: string
  description: string | null
  slug: string | null
  /** Null when the Basket has no Style. */
  style: BasketStyleDTO | null
  members: string[]
  /** Each member's Market (ISO-2 listing country), null while unknown. */
  member_markets: Record<string, string | null>
}

export interface BasketListResponse {
  baskets: BasketDTO[]
  count: number
}

/**
 * Every visible Basket's index, keyed by Basket id, in the bulk market-data
 * columnar shape (`adj_close` repeats `close`: the index is already adjusted).
 */
export interface BulkBasketIndexResponse {
  data: Record<string, CloseSeriesDTO>
  errors: Record<string, string>
}

/** One of the user's Portfolios that currently holds a Basket member. */
export interface HoldingPortfolioDTO {
  id: number
  name: string
}

export interface BasketMemberDTO {
  symbol: string
  name: string | null
  held_in: HoldingPortfolioDTO[]
}

export interface BasketMembersResponse {
  members: BasketMemberDTO[]
  count: number
}

export interface BasketCreateRequest {
  name: string
  description?: string | null
}

/** Omitted fields stay; a null `style` clears it. */
export interface BasketUpdateRequest {
  name?: string
  description?: string | null
  style?: BasketStyleKeyDTO | null
}

export interface BasketCopyRequest {
  name?: string
}

export interface BasketMemberAddRequest {
  symbol: string
}

/** Instruments to import, as text: Yahoo symbols or TradingView Codes. */
export interface BasketImportRequest {
  text: string
}

/** Create a Personal Basket from an import. */
export interface BasketImportCreateRequest extends BasketImportRequest {
  name: string
  description?: string | null
}

export type BasketImportStatusDTO = 'ok' | 'duplicate' | 'unknown' | 'ambiguous'

export interface BasketImportEntryDTO {
  input: string
  status: BasketImportStatusDTO
  symbol: string | null
  name: string | null
  market: string | null
  new: boolean
  candidates: string[]
  reason: string | null
}

export interface BasketImportPreviewResponse {
  entries: BasketImportEntryDTO[]
  to_add: number
  skipped: number
  blocked: number
}

/** What an import did; `basket` is null when an unresolved entry refused it. */
export interface BasketImportResponse {
  entries: BasketImportEntryDTO[]
  added: number
  skipped: number
  blocked: number
  basket: BasketDTO | null
}
