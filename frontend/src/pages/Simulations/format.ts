import { fmtPct } from '../../components/portfolio/format'

/** A return or excess return, signed; "—" when there is none. */
export function fmtReturn(value: number | null | undefined): string {
  if (value === null || value === undefined) return '—'
  return `${value > 0 ? '+' : ''}${fmtPct(value)}`
}

export const horizonLabel = (months: number) => `${months} months`

/** A number of units or a price as shown (rebased when Blind); "—" when unknown. */
export function fmtNumber(value: number | null, digits = 2): string {
  return value === null ? '—' : value.toLocaleString('en-US', { maximumFractionDigits: digits, minimumFractionDigits: 0 })
}
