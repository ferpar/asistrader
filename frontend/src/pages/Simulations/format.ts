import { fmtPct } from '../../components/portfolio/format'

/** A return or excess return, signed; "—" when there is none. */
export function fmtReturn(value: number | null | undefined): string {
  if (value === null || value === undefined) return '—'
  return `${value > 0 ? '+' : ''}${fmtPct(value)}`
}

export const horizonLabel = (months: number) => `${months} months`
