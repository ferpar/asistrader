import { fmtMoney, fmtPct } from '../../components/portfolio/format'
import type { Decimal } from '../../domain/shared/Decimal'
import type { SimulationOrder } from '../../domain/simulation/types'
import { fmtUnits } from '../Portfolio/format'

/** A return or excess return, signed; "—" when there is none. */
export function fmtReturn(value: number | null | undefined): string {
  if (value === null || value === undefined) return '—'
  return `${value > 0 ? '+' : ''}${fmtPct(value)}`
}

export const horizonLabel = (months: number) => `${months} months`

/** Money in the Simulation's currency. */
export const money = (value: Decimal, currency: string) => fmtMoney(value.toNumber(), currency)

/** What an order asks for, as its Player placed it: an amount, a share of the holding, or units. */
export function orderSize(order: SimulationOrder, currency: string): string {
  if (order.amount) return money(order.amount, currency)
  if (order.fraction !== null) return `${fmtPct(order.fraction, 0)} of the holding`
  return `${fmtUnits(order.units)} units`
}
