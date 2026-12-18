import type { ConvictionDTO, ConvictionEntryDTO } from '../../types/conviction'
import { isConvictionValue, type Conviction, type ConvictionEntry, type ConvictionValue } from './types'

/** The backend validates -2..+2; anything else reads as no value. */
function mapValue(value: number | null): ConvictionValue | null {
  return isConvictionValue(value) ? value : null
}

function mapEntry(dto: ConvictionEntryDTO): ConvictionEntry {
  return { value: mapValue(dto.value), setAt: new Date(dto.set_at) }
}

export function mapConviction(dto: ConvictionDTO): Conviction {
  return {
    symbol: dto.symbol,
    value: mapValue(dto.value),
    setAt: dto.set_at === null ? null : new Date(dto.set_at),
    history: dto.history.map(mapEntry),
  }
}
