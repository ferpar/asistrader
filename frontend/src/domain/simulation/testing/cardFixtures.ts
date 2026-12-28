import type { SimulationCardDTO, SimulationPivotDTO, SimulationRadarResponse } from '../../../types/simulation'

/** A pivot as the server serves it: dated when Named, `date` null when Blind. */
export function pivotDTO(overrides: Partial<SimulationPivotDTO> = {}): SimulationPivotDTO {
  return { index: 10, rsi: 72, price: 104, date: '2019-03-01', session_offset: -2, ...overrides }
}

/**
 * A Named card as the server serves it: ACME on 2019-03-05, bullish
 * structure, LR 50d up, Momentum Score 0.12, RSI 64 with a bearish
 * divergence. Override anything; `blindCardDTO` hides it the Blind way.
 */
export function cardDTO(overrides: Partial<SimulationCardDTO> = {}): SimulationCardDTO {
  return {
    id: 'ACME',
    symbol: 'ACME',
    name: 'Acme Corp',
    market: 'US',
    exchange: 'NYSE',
    last_close: { close: 105.5, date: '2019-03-05', session_offset: 0 },
    sma: { sma5: 104, sma20: 101, sma50: 98, sma200: 90, structure: '0123', bullish_score: 10 },
    sma_proportions: [
      { key: '200', value: 90, position: 0 },
      { key: '50', value: 98, position: 0.52 },
      { key: '20', value: 101, position: 0.71 },
      { key: '5', value: 104, position: 0.9 },
      { key: 'P', value: 105.5, position: 1 },
    ],
    price_changes: { avg_change_50d: 0.3, avg_change_pct_50d: 0.003, avg_change_5d: 0.5, avg_change_pct_5d: 0.005 },
    linear_regression: {
      lr20: { slope: 0.4, slope_pct: 0.004, annualized_tir: 1.46, r2: 0.8 },
      lr50: { slope: 0.25, slope_pct: 0.0025, annualized_tir: 0.91, r2: 0.7 },
      lr200: { slope: 0.1, slope_pct: 0.001, annualized_tir: 0.37, r2: 0.6 },
    },
    rsi: {
      series: [null, 55, 60, 64],
      latest: 64,
      pivots: { highs: [pivotDTO()], lows: [] },
      divergence: {
        bearish: {
          pivots: [pivotDTO({ index: 1, rsi: 75, date: '2019-02-01', session_offset: -21 }), pivotDTO()],
          rsi_slope: -0.1,
          price_slope_pct: 0.002,
          touch_count: 2,
          strength: 'moderate',
        },
        bullish: null,
      },
    },
    momentum: { r1m: 0.05, r3m: 0.1, r6m: 0.2, r1y: 0.3, score: 0.12 },
    clean_momentum: {
      fit1m: { trend: 0.04, r2: 0.5 },
      fit3m: { trend: 0.1, r2: 0.8 },
      fit6m: { trend: 0.2, r2: 0.9 },
      fit1y: { trend: 0.3, r2: 0.95 },
      score: 0.11,
    },
    error: null,
    ...overrides,
  }
}

/** A card the Blind way: an alias, no names or dates, pivots counted in sessions. */
export function blindCardDTO(alias: string, overrides: Partial<SimulationCardDTO> = {}): SimulationCardDTO {
  const named = cardDTO()
  const undated = (p: SimulationPivotDTO) => ({ ...p, date: null })
  return {
    ...named,
    id: alias,
    symbol: null,
    name: null,
    market: null,
    exchange: null,
    last_close: { close: 117.2, date: null, session_offset: 0 },
    rsi: {
      ...named.rsi,
      pivots: { highs: named.rsi.pivots.highs.map(undated), lows: [] },
      divergence: {
        bearish: {
          ...named.rsi.divergence.bearish!,
          pivots: named.rsi.divergence.bearish!.pivots.map(undated),
        },
        bullish: null,
      },
    },
    ...overrides,
  }
}

export function radarDTO(overrides: Partial<SimulationRadarResponse> = {}): SimulationRadarResponse {
  return {
    simulation_id: 1,
    status: 'ready',
    sessions_elapsed: 0,
    date: '2019-03-05',
    instruments: [cardDTO()],
    benchmark: cardDTO({ id: '^GSPC', symbol: '^GSPC', name: 'S&P 500', momentum: null, clean_momentum: null }),
    ...overrides,
  }
}
