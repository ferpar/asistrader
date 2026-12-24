import type {
  SimulationCardDTO,
  SimulationDivergenceDTO,
  SimulationPivotDTO,
  SimulationRadarResponse,
  SimulationRegressionDTO,
} from '../../types/simulation'
import { applyGroupedView, withoutTrades, type RadarViewState } from '../radar/filterSort'
import type { DivergenceSignal, LinearRegressionResult, RsiPivot, TickerIndicators } from '../radar/types'

/**
 * A Simulation's Radar (ADR 0011): the cards the server computed for the
 * Simulation Date, adapted to the types the live Radar's card components and
 * filters take. The browser never computes a card; it only relabels.
 *
 * A Blind card carries no date: its id is its alias, its prices are rebased,
 * and its RSI pivots are labelled by sessions back from its last close
 * ("12 sessions ago") where the live Radar shows their dates.
 */

/** One card on the simulated Radar. */
export interface SimulatedCard {
  /** What the Player calls it and orders name: the Symbol when Named, the alias when Blind. */
  id: string
  name: string | null
  /** In the Simulation's currency (rebased when Blind); dated only when Named. */
  lastClose: { close: number; date: string | null } | null
  /** Instrument cards have a Momentum Score; the Benchmark's doesn't. */
  hasMomentum: boolean
  /** The card as the Radar's components and filters take it. */
  indicators: TickerIndicators
}

/** The Simulation Date's Radar: `pending` until the worker stores it (reads never compute). */
export type SimulatedRadar =
  | { status: 'pending'; sessionsElapsed: number }
  | {
      status: 'ready'
      sessionsElapsed: number
      /** Null when Blind. */
      date: string | null
      instruments: SimulatedCard[]
      benchmark: SimulatedCard | null
    }

/** A day on a Blind card: sessions back from its last close (`offset` ≤ 0). */
export function sessionsAgoLabel(offset: number): string {
  const back = Math.abs(offset)
  if (back === 0) return 'last session'
  return back === 1 ? '1 session ago' : `${back} sessions ago`
}

function pivot(p: SimulationPivotDTO): RsiPivot {
  // `price` isn't drawn on a card (a divergence carries its slope); NaN
  // stands in when the server has none.
  return { index: p.index, rsi: p.rsi, price: p.price ?? Number.NaN, date: p.date ?? sessionsAgoLabel(p.session_offset) }
}

function divergence(d: SimulationDivergenceDTO | null): DivergenceSignal | null {
  if (!d) return null
  return {
    pivots: d.pivots.map(pivot),
    rsiSlope: d.rsi_slope,
    priceSlopePct: d.price_slope_pct,
    touchCount: d.touch_count,
    strength: d.strength,
  }
}

const regression = (lr: SimulationRegressionDTO): LinearRegressionResult => ({
  slope: lr.slope,
  slopePct: lr.slope_pct,
  r2: lr.r2,
})

/** A server card as the Radar's card components and filters take it. */
export function toIndicators(card: SimulationCardDTO): TickerIndicators {
  const close = card.last_close?.close ?? null
  const date = card.last_close?.date ?? null
  const m = card.momentum
  return {
    symbol: card.id,
    name: card.name,
    currentPrice: close,
    sma: {
      sma5: card.sma.sma5,
      sma20: card.sma.sma20,
      sma50: card.sma.sma50,
      sma200: card.sma.sma200,
      structure: card.sma.structure,
      bullishScore: card.sma.bullish_score,
    },
    priceChanges: {
      avgChange50d: card.price_changes.avg_change_50d,
      avgChangePct50d: card.price_changes.avg_change_pct_50d,
      avgChange5d: card.price_changes.avg_change_5d,
      avgChangePct5d: card.price_changes.avg_change_pct_5d,
    },
    linearRegression: {
      lr20: regression(card.linear_regression.lr20),
      lr50: regression(card.linear_regression.lr50),
      lr200: regression(card.linear_regression.lr200),
    },
    rsi: {
      series: card.rsi.series,
      latest: card.rsi.latest,
      pivots: { highs: card.rsi.pivots.highs.map(pivot), lows: card.rsi.pivots.lows.map(pivot) },
      divergence: {
        bearish: divergence(card.rsi.divergence.bearish),
        bullish: divergence(card.rsi.divergence.bullish),
      },
    },
    momentum: m
      ? { r1m: m.r1m, r3m: m.r3m, r6m: m.r6m, r1y: m.r1y, score: m.score }
      : { r1m: null, r3m: null, r6m: null, r1y: null, score: null },
    // Only the last close, and only when it is dated (Named): the cards read
    // the Last Close from here, and nothing else on a past date does.
    datedCloses: close !== null && date !== null ? [{ date, close }] : [],
    error: card.error,
  }
}

export function toSimulatedCard(card: SimulationCardDTO): SimulatedCard {
  const close = card.last_close?.close ?? null
  return {
    id: card.id,
    name: card.name,
    lastClose: close === null ? null : { close, date: card.last_close?.date ?? null },
    hasMomentum: card.momentum !== null,
    indicators: toIndicators(card),
  }
}

export function mapSimulatedRadar(dto: SimulationRadarResponse): SimulatedRadar {
  if (dto.status === 'pending') return { status: 'pending', sessionsElapsed: dto.sessions_elapsed }
  return {
    status: 'ready',
    sessionsElapsed: dto.sessions_elapsed,
    date: dto.date,
    instruments: dto.instruments.map(toSimulatedCard),
    benchmark: dto.benchmark ? toSimulatedCard(dto.benchmark) : null,
  }
}

/**
 * The cards the Radar shows under `view`, in its order: its filters and sort
 * on the cards, with everything about Trades set aside as the engine does
 * (`withoutTrades`). A Blind card's id is its alias, so sorting and
 * searching by Symbol reads aliases and gives nothing away.
 */
export function simulatedRadarRows(cards: readonly SimulatedCard[], view: RadarViewState): SimulatedCard[] {
  const byId = new Map(cards.map((c) => [c.id, c]))
  const { indicators } = applyGroupedView(
    cards.map((c) => c.indicators),
    {},
    {},
    withoutTrades(view),
  )
  return indicators.map((i) => byId.get(i.symbol)!)
}
