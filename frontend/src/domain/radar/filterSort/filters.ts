import type { TickerIndicators, PriceChanges, DatedClose } from '../types'
import type { TradeWithMetrics, LiveMetrics } from '../../trade/types'
import {
  computeTimelineRange,
  computeDrift,
  type DriftState,
} from '../../../utils/timelineExpectations'
import { computePriceChangesAsOf, RSI_OVERBOUGHT, RSI_OVERSOLD } from '../indicators'
import type {
  StructureCategory,
  TrendSignFilter,
  MomentumFilter,
  RsiZoneFilter,
  DivergenceFilter,
  ActivityFilter,
  ProximityFilter,
  TickerScope,
  TradeScope,
} from './types'

export function classifyStructure(
  structure: string | null,
): 'bullish' | 'bearish' | 'mixed' | null {
  if (!structure) return null
  if (structure.startsWith('0')) return 'bullish'
  if (structure.startsWith('4')) return 'bearish'
  return 'mixed'
}

/** Every one of the ten pairs in bullish order: the score is the test, since ties also give the code "01234". */
const STACKED_SCORE = 10

function matchesStructure(indicator: TickerIndicators, filter: StructureCategory): boolean {
  if (filter === 'any') return true
  if (filter === 'stacked') return indicator.sma.bullishScore === STACKED_SCORE
  return classifyStructure(indicator.sma.structure) === filter
}

function matchesTrend(indicator: TickerIndicators, filter: TrendSignFilter): boolean {
  if (filter === 'any') return true
  const { lr20, lr50, lr200 } = indicator.linearRegression
  if (filter === 'allUp') return [lr20, lr50, lr200].every((lr) => lr.slope !== null && lr.slope > 0)
  const slope = lr50.slope
  if (slope === null) return false
  return filter === 'up' ? slope > 0 : slope < 0
}

function matchesMomentum(indicator: TickerIndicators, filter: MomentumFilter): boolean {
  if (filter === 'any') return true
  const score = indicator.momentum.score
  if (score === null) return false
  return filter === 'positive' ? score > 0 : score < 0
}

export function classifyRsiZone(
  latest: number | null,
): 'overbought' | 'oversold' | 'neutral' | null {
  if (latest === null) return null
  if (latest >= RSI_OVERBOUGHT) return 'overbought'
  if (latest <= RSI_OVERSOLD) return 'oversold'
  return 'neutral'
}

function matchesRsiZone(indicator: TickerIndicators, filter: RsiZoneFilter): boolean {
  if (filter === 'any') return true
  return classifyRsiZone(indicator.rsi.latest) === filter
}

function matchesDivergence(indicator: TickerIndicators, filter: DivergenceFilter): boolean {
  if (filter === 'any') return true
  const { bearish, bullish } = indicator.rsi.divergence
  if (filter === 'present') return bearish !== null || bullish !== null
  if (filter === 'bullish') return bullish !== null
  if (filter === 'bearish') return bearish !== null
  return bearish === null && bullish === null // 'none'
}

function matchesActivity(trades: TradeWithMetrics[], filter: ActivityFilter): boolean {
  if (filter === 'any') return true
  const hasOpen = trades.some((t) => t.status === 'open')
  const hasPlan = trades.some((t) => t.status === 'plan')
  const hasOrdered = trades.some((t) => t.status === 'ordered')
  const hasActive = hasOpen || hasPlan || hasOrdered
  if (filter === 'hasOpen') return hasOpen
  if (filter === 'hasPlan') return hasPlan
  if (filter === 'hasActive') return hasActive
  return !hasActive
}

/**
 * Case-insensitive substring search over a row's text fields (symbol, name…).
 * An empty or blank query matches everything; empty fields never match.
 */
export function matchesText(search: string, fields: readonly (string | null | undefined)[]): boolean {
  const q = search.trim().toLowerCase()
  if (!q) return true
  return fields.some((f) => !!f && f.toLowerCase().includes(q))
}

function matchesSearch(indicator: TickerIndicators, search: string): boolean {
  return matchesText(search, [indicator.symbol, indicator.name])
}

export function filterTicker(
  indicator: TickerIndicators,
  trades: TradeWithMetrics[],
  scope: TickerScope,
): boolean {
  if (scope.hideErrored && indicator.error) return false
  if (!matchesSearch(indicator, scope.search)) return false
  if (!matchesStructure(indicator, scope.structure)) return false
  if (!matchesTrend(indicator, scope.trendSign)) return false
  if (!matchesMomentum(indicator, scope.momentum)) return false
  if (!matchesRsiZone(indicator, scope.rsiZone)) return false
  if (!matchesDivergence(indicator, scope.divergence)) return false
  if (!matchesActivity(trades, scope.activity)) return false
  return true
}

function toIsoDay(d: Date): string {
  return d.toISOString().slice(0, 10)
}

function baselineDate(trade: TradeWithMetrics): Date | null {
  if (trade.status === 'open') return trade.dateActual
  if (trade.status === 'plan' || trade.status === 'ordered') return trade.datePlanned
  return null
}

export function computeTradeDrift(
  trade: TradeWithMetrics,
  liveMetric: LiveMetrics | undefined,
  priceChanges: PriceChanges,
  datedCloses: DatedClose[],
  now: Date = new Date(),
): DriftState | null {
  if (!liveMetric?.currentPrice) return null
  let target
  if (trade.status === 'open') target = trade.takeProfit
  else if (trade.status === 'plan' || trade.status === 'ordered') target = trade.entryPrice
  else return null

  const baseline = baselineDate(trade)
  if (!baseline) return null
  const baselineKey = toIsoDay(baseline)
  const nowKey = toIsoDay(now)
  if (baselineKey >= nowKey) return null

  const dynamic = computeTimelineRange(liveMetric.currentPrice, target, priceChanges)
  const projected = computeTimelineRange(
    liveMetric.currentPrice,
    target,
    computePriceChangesAsOf(datedCloses, baselineKey),
  )
  return computeDrift(dynamic, projected)?.state ?? null
}

function matchesProximity(
  liveMetric: LiveMetrics | undefined,
  filter: ProximityFilter,
): boolean {
  if (!filter) return true
  if (!liveMetric) return false
  const ratio = filter.withinPct / 100
  if (filter.target === 'sl') {
    const d = liveMetric.distanceToSL?.toNumber() ?? null
    if (d === null) return false
    return d >= 1 - ratio
  }
  if (filter.target === 'tp') {
    const d = liveMetric.distanceToTP?.toNumber() ?? null
    if (d === null) return false
    return d >= 1 - ratio
  }
  const d = liveMetric.distanceToPE?.toNumber() ?? null
  if (d === null) return false
  return Math.abs(d) <= ratio
}

export interface TradeFilterContext {
  priceChanges: PriceChanges
  datedCloses: DatedClose[]
}

export function filterTrade(
  trade: TradeWithMetrics,
  liveMetric: LiveMetrics | undefined,
  scope: TradeScope,
  ctx: TradeFilterContext,
  now: Date = new Date(),
): boolean {
  if (scope.status !== 'any' && trade.status !== scope.status) return false

  if (scope.pnlSign !== 'any') {
    if (trade.status !== 'open') return false
    const pct = liveMetric?.unrealizedPnLPct?.toNumber() ?? null
    if (pct === null) return false
    if (scope.pnlSign === 'winning' && pct <= 0) return false
    if (scope.pnlSign === 'losing' && pct >= 0) return false
  }

  if (scope.drift !== 'any') {
    const state = computeTradeDrift(trade, liveMetric, ctx.priceChanges, ctx.datedCloses, now)
    if (state !== scope.drift) return false
  }

  if (!matchesProximity(liveMetric, scope.proximity)) return false

  return true
}

export function hasAnyTradeFilter(scope: TradeScope): boolean {
  return (
    scope.status !== 'any' ||
    scope.pnlSign !== 'any' ||
    scope.drift !== 'any' ||
    scope.proximity !== null
  )
}
