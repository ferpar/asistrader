import type { AnyAlert, EntryAlert, HitKind, SLTPAlert, LayeredAlert, SplitAlert } from '../domain/trade/types'
import { formatPrice } from './priceFormat'

/**
 * Builds the human-readable text for a detection alert.
 *
 * The backend reports alerts as structured data (prices, units, dates) but no
 * longer formats the message string — prices must be shown in the ticker's own
 * currency, which only the frontend knows how to render. Each alert carries the
 * ticker `currency` and `priceHint` so `formatPrice` can format prices natively.
 */
export function buildAlertMessage(alert: AnyAlert): string {
  if (alert.alertKind === 'entry') return buildEntryMessage(alert as EntryAlert)
  if (alert.alertKind === 'layered') return buildLayeredMessage(alert as LayeredAlert)
  if (alert.alertKind === 'split') return buildSplitMessage(alert as SplitAlert)
  return buildSltpMessage(alert as SLTPAlert)
}

/** "2-for-1", "3-for-2", "1-for-25": a split's ratio (new units per old). */
export function describeSplitRatio(ratio: number): string {
  for (let q = 1; q <= 10; q++) {
    const p = Math.round(ratio * q)
    if (p > 0 && Math.abs(p / q / ratio - 1) < 1e-6) return `${p}-for-${q}`
  }
  const inverse = 1 / ratio
  for (let p = 1; p <= 10; p++) {
    const q = Math.round(inverse * p)
    if (q > 0 && Math.abs(q / p / inverse - 1) < 1e-6) return `${p}-for-${q}`
  }
  return `ratio ${Number(ratio.toPrecision(4))}`
}

const BROKER_CHECK = "Check your broker's orders: many brokers cancel open orders on a split."

function buildSplitMessage(a: SplitAlert): string {
  const event = a.spinOff
    ? `${a.ticker} spin-off on ${a.hitDate} (ratio ${Number(a.ratio.toPrecision(4))})`
    : `${a.ticker} split ${describeSplitRatio(a.ratio)} on ${a.hitDate}`
  const units = (n: number | null) => (n === null ? '?' : n.toLocaleString())
  if (a.outcome === 'already_new') {
    return `${event}: this Trade was already in the new basis, nothing changed.`
  }
  if (a.outcome === 'canceled') {
    return `${event} left no whole unit: Trade canceled.`
  }
  if (a.outcome === 'closed') {
    const at = a.exitPrice ? ` at ${price(a, a.exitPrice.toNumber())} each` : ''
    return `${event} left no whole unit: Trade closed, ${units(a.unitsBefore)} units paid out${at}.`
  }
  const changes = [`${units(a.unitsBefore)} → ${units(a.unitsAfter)} units`]
  if (a.entryBefore && a.entryAfter) {
    changes.push(`entry ${price(a, a.entryBefore.toNumber())} → ${price(a, a.entryAfter.toNumber())}`)
  }
  const counts = new Map<string, number>()
  for (const lv of a.levels) counts.set(lv.levelType, (counts.get(lv.levelType) ?? 0) + 1)
  for (const lv of a.levels) {
    const label = lv.levelType.toUpperCase() + ((counts.get(lv.levelType) ?? 0) > 1 ? String(lv.orderIndex) : '')
    changes.push(`${label} ${price(a, lv.priceBefore.toNumber())} → ${price(a, lv.priceAfter.toNumber())}`)
  }
  const fraction = a.cashUnits ? Number(a.cashUnits.toPrecision(3)) : null
  const cash = fraction === null
    ? ''
    : a.cashPrice
      ? ` ${fraction} units paid out in cash at ${price(a, a.cashPrice.toNumber())}.`
      : ` ${fraction} units to be paid out in cash at the first close on or after it.`
  return `${event}: ${changes.join(', ')}.${cash} ${BROKER_CHECK}`
}

function price(alert: { currency: string | null; priceHint: number | null }, value: number): string {
  return formatPrice(value, alert.currency, alert.priceHint)
}

/**
 * Short suffix conveying *how* the hit was detected. Surfaces gap fills,
 * gap-on-entry, and unverifiable open-day candidates so users don't have to
 * open the trace modal to understand a suspect alert.
 */
export function hitKindSuffix(
  kind: HitKind,
  ctx: { currency: string | null; priceHint: number | null; barOpen: { toNumber(): number } | null; prevClose: { toNumber(): number } | null },
): string {
  switch (kind) {
    case 'intraday':
      return ''
    case 'gap':
      if (ctx.barOpen && ctx.prevClose) {
        return ` (gap from ${price(ctx, ctx.prevClose.toNumber())} to ${price(ctx, ctx.barOpen.toNumber())})`
      }
      return ' (gap fill)'
    case 'gap_on_entry':
      if (ctx.barOpen) {
        return ` (gap on entry day, open ${price(ctx, ctx.barOpen.toNumber())})`
      }
      return ' (gap on entry day)'
    case 'unverifiable':
      return ' (unverifiable — touched on entry day)'
  }
}

function buildEntryMessage(a: EntryAlert): string {
  const suffix = hitKindSuffix(a.hitKind, a)
  if (a.autoOpened) {
    return `${a.ticker}: Entry hit on ${a.hitDate}. Trade auto-opened${suffix}.`
  }
  return `${a.ticker}: Entry hit on ${a.hitDate} at ${price(a, a.entryPrice.toNumber())}${suffix}. Review to open.`
}

function buildSltpMessage(a: SLTPAlert): string {
  if (a.hitType === 'both') {
    return `${a.ticker}: Both SL and TP hit on ${a.hitDate}. Manual resolution required.`
  }
  const label = a.hitType === 'sl' ? 'Stop Loss' : 'Take Profit'
  const suffix = hitKindSuffix(a.hitKind, a)
  const alsoSuffix = a.alsoWouldHaveHit.length > 0
    ? ` — ${a.alsoWouldHaveHit.join(',').toUpperCase()} would have also hit`
    : ''
  if (a.autoClosed) {
    return `${a.ticker}: ${label} hit on ${a.hitDate}. Trade auto-closed at ${price(a, a.hitPrice.toNumber())}${suffix}${alsoSuffix}.`
  }
  return `${a.ticker}: ${label} hit on ${a.hitDate} at ${price(a, a.hitPrice.toNumber())}${suffix}${alsoSuffix}. Consider closing manually.`
}

function buildLayeredMessage(a: LayeredAlert): string {
  const label = a.levelType === 'tp' ? 'Take Profit' : 'Stop Loss'
  const suffix = hitKindSuffix(a.hitKind, a)
  if (a.remainingUnits === 0) {
    return `${a.ticker}: ${label} ${a.levelIndex} hit on ${a.hitDate}. Trade fully closed${suffix}.`
  }
  return `${a.ticker}: ${label} ${a.levelIndex} hit on ${a.hitDate}. Closed ${a.unitsClosed} units at ${price(a, a.hitPrice.toNumber())}${suffix}.`
}
