import type {
  SimulationCardDTO,
  SimulationDivergenceDTO,
  SimulationPivotDTO,
  SimulationRadarResponse,
  SimulationRegressionDTO,
} from '../../types/simulation'
import { applyGroupedView, withoutTrades, type RadarViewState } from '../radar/filterSort'
import { EMPTY_CLEAN_MOMENTUM, EMPTY_MOMENTUM } from '../radar/indicatorBuild'
import type {
  CleanMomentum,
  DivergenceSignal,
  LinearRegressionResult,
  MomentumScore,
  RsiPivot,
  TickerIndicators,
} from '../radar/types'

/**
 * A Simulation's Radar (ADR 0011): the cards the server computed for the
 * Simulation Date, adapted to the types the live Radar's card components and
 * filters take. The browser never computes a card; it only relabels.
 *
 * A Blind card carries no date: its id is its alias, its prices are rebased,
 * and its RSI pivots carry no date but their sessions back from its last
 * close (`sessionOffset`), which the card shows instead ("12 sessions ago").
 */

/** A card's indicators as the Radar's sections take them; its two momentum measures are the card's own. */
export type SimulatedIndicators = Omit<TickerIndicators, 'momentum' | 'cleanMomentum'>

/** One card on the simulated Radar. */
export interface SimulatedCard {
  /** What the Player calls it and orders name: the Symbol when Named, the alias when Blind. */
  id: string
  name: string | null
  /** In the Simulation's currency (rebased when Blind); dated only when Named. */
  lastClose: { close: number; date: string | null } | null
  /** An instrument card's Momentum Score; null on the Benchmark's (the Radar shows none). */
  momentum: MomentumScore | null
  /** Likewise its Clean Momentum. */
  cleanMomentum: CleanMomentum | null
  indicators: SimulatedIndicators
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

function pivot(p: SimulationPivotDTO): RsiPivot {
  return { index: p.index, rsi: p.rsi, price: p.price, date: p.date, sessionOffset: p.session_offset }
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

/** A server card's indicators as the Radar's card sections take them. */
export function toIndicators(card: SimulationCardDTO): SimulatedIndicators {
  const close = card.last_close?.close ?? null
  const date = card.last_close?.date ?? null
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
    momentum: card.momentum && { ...card.momentum },
    cleanMomentum: card.clean_momentum && { ...card.clean_momentum },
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
 *
 * Instrument cards always have both momentum measures; one without (only the
 * Benchmark's, which isn't filtered) filters and sorts as one with too little
 * history for a score.
 */
export function simulatedRadarRows(cards: readonly SimulatedCard[], view: RadarViewState): SimulatedCard[] {
  const byId = new Map(cards.map((c) => [c.id, c]))
  const { indicators } = applyGroupedView(
    cards.map(
      (c): TickerIndicators => ({
        ...c.indicators,
        momentum: c.momentum ?? EMPTY_MOMENTUM,
        cleanMomentum: c.cleanMomentum ?? EMPTY_CLEAN_MOMENTUM,
      }),
    ),
    {},
    {},
    withoutTrades(view),
  )
  return indicators.map((i) => byId.get(i.symbol)!)
}
