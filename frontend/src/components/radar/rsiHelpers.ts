import { RSI_OVERBOUGHT, RSI_OVERSOLD } from '../../domain/radar/indicators'
import type { DivergenceSignal, RsiPivot } from '../../domain/radar/types'
import styles from './RadarTickerCard.module.css'

/** Sign-coloring class for an RSI value: bearish in overbought, bullish in
 *  oversold, neutral otherwise. Both radar cards reuse the ticker card's
 *  stylesheet, so the same color tokens apply. */
export function getRsiTone(value: number | null): string {
  if (value === null) return ''
  if (value >= RSI_OVERBOUGHT) return styles.bearish
  if (value <= RSI_OVERSOLD) return styles.bullish
  return ''
}

/** A day on a Blind Simulation's card: sessions back from its last close (`offset` ≤ 0). */
export function sessionsAgoLabel(offset: number): string {
  const back = Math.abs(offset)
  if (back === 0) return 'last session'
  return back === 1 ? '1 session ago' : `${back} sessions ago`
}

/** A pivot's day: its date, or, where dates are hidden, how many sessions back it was. */
export function pivotDay(p: RsiPivot): string {
  if (p.date !== null) return p.date
  return p.sessionOffset === undefined ? '—' : sessionsAgoLabel(p.sessionOffset)
}

export function divergenceRange(d: DivergenceSignal): string {
  return `${pivotDay(d.pivots[0])} → ${pivotDay(d.pivots[d.pivots.length - 1])}`
}

export function divergenceTitle(d: DivergenceSignal): string {
  return `${d.touchCount} touches · ${d.strength}\nPivots: ${d.pivots
    .map(pivotDay)
    .join(', ')}`
}
