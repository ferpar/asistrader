import type {
  BasketDTO,
  BasketImportEntryDTO,
  BasketImportPreviewResponse,
  BasketImportResponse,
  BasketMemberDTO,
  BasketStyleDTO,
} from '../../types/basket'
import type { CloseSeriesDTO } from '../../types/radar'
import type {
  Basket,
  BasketImportEntry,
  BasketImportOutcome,
  BasketImportPreview,
  BasketMember,
  BasketStyle,
} from './types'
import type { LevelPoint } from '../shared/rebase'

export function mapBasket(dto: BasketDTO): Basket {
  return {
    id: dto.id,
    kind: dto.kind,
    name: dto.name,
    description: dto.description,
    slug: dto.slug,
    style: dto.style ? mapBasketStyle(dto.style) : null,
    members: dto.members,
    memberMarkets: dto.member_markets ?? {},
  }
}

export function mapBasketStyle(dto: BasketStyleDTO): BasketStyle {
  return { key: dto.key, name: dto.name, driver: dto.driver, sensitivities: dto.sensitivities }
}

/** A Basket Index series: its `close` column is the index level. */
export function mapBasketIndex(dto: CloseSeriesDTO): LevelPoint[] {
  return dto.dates.map((date, i) => ({ date, value: dto.close[i] }))
}

export function mapImportEntry(dto: BasketImportEntryDTO): BasketImportEntry {
  return {
    input: dto.input,
    status: dto.status,
    symbol: dto.symbol,
    name: dto.name,
    market: dto.market,
    isNew: dto.new,
    candidates: dto.candidates,
    reason: dto.reason,
  }
}

export function mapImportPreview(dto: BasketImportPreviewResponse): BasketImportPreview {
  return { entries: dto.entries.map(mapImportEntry), toAdd: dto.to_add, skipped: dto.skipped, blocked: dto.blocked }
}

export function mapImportOutcome(dto: BasketImportResponse): BasketImportOutcome {
  return {
    entries: dto.entries.map(mapImportEntry),
    added: dto.added,
    skipped: dto.skipped,
    blocked: dto.blocked,
    basket: dto.basket ? mapBasket(dto.basket) : null,
  }
}

export function mapBasketMember(dto: BasketMemberDTO): BasketMember {
  return {
    symbol: dto.symbol,
    name: dto.name,
    heldIn: dto.held_in.map((p) => ({ id: p.id, name: p.name })),
  }
}
