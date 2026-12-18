import { Decimal } from '../shared/Decimal'
import type { ClosedLot } from './types'

/**
 * Totals of Closed Lots, summed in Decimal (big.js). Realized Gain is only
 * ever summed from the Closed Lots the backend reports, so a Sell's total is
 * the sum of its parts and the grand total is the Portfolio's Realized Gain.
 * Numbers are taken out (`toNumber`) only to format, sort or filter.
 */
export interface ClosedLotTotals {
  count: number
  /** Split-adjusted, so only meaningful within one instrument. */
  units: Decimal
  cost: Decimal
  proceeds: Decimal
  realizedGain: Decimal
  /** Relative to cost; null without cost. */
  realizedGainPct: number | null
}

export function closedLotTotals(lots: readonly ClosedLot[]): ClosedLotTotals {
  const sum = (pick: (lot: ClosedLot) => Decimal) =>
    lots.reduce((acc, lot) => acc.plus(pick(lot)), Decimal.zero())
  const cost = sum((l) => l.cost)
  const realizedGain = sum((l) => l.realizedGain)
  return {
    count: lots.length,
    units: sum((l) => l.units),
    cost,
    proceeds: sum((l) => l.proceeds),
    realizedGain,
    realizedGainPct: cost.isZero() ? null : realizedGain.div(cost).toNumber(),
  }
}

/** Each Sell's Closed Lots (oldest Lot first), by the Sell's Transaction id. */
export function closedLotsBySell(lots: readonly ClosedLot[]): Map<number, ClosedLot[]> {
  const bySell = new Map<number, ClosedLot[]>()
  for (const lot of lots) {
    const parts = bySell.get(lot.sellTransactionId)
    if (parts) parts.push(lot)
    else bySell.set(lot.sellTransactionId, [lot])
  }
  return bySell
}

/** One instrument's Closed Lots and their totals. */
export interface ClosedLotGroup {
  ticker: string
  lots: ClosedLot[]
  totals: ClosedLotTotals
}

/** Closed Lots grouped by instrument, tickers in alphabetical order, each
 *  group's Lots in the order given. */
export function groupClosedLotsByTicker(lots: readonly ClosedLot[]): ClosedLotGroup[] {
  const byTicker = new Map<string, ClosedLot[]>()
  for (const lot of lots) {
    const group = byTicker.get(lot.ticker)
    if (group) group.push(lot)
    else byTicker.set(lot.ticker, [lot])
  }
  return [...byTicker.entries()]
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([ticker, group]) => ({ ticker, lots: group, totals: closedLotTotals(group) }))
}
