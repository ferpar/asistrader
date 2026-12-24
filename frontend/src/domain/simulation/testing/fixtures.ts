import type { RevealReady, Simulation, TrainingRecord } from '../types'
import type { StoredSimulation } from './InMemorySimulationRepository'

/** A Simulation's settings, Blind and running unless overridden. */
export function simulationFixture(overrides: Partial<Simulation> = {}): Simulation {
  return {
    id: 1,
    mode: 'blind',
    status: 'active',
    player: { apiKeyId: null, name: null },
    horizonMonths: 3,
    benchmark: 'Benchmark A',
    currency: 'EUR',
    capital: 10000,
    fee: 0.001,
    sessionsElapsed: 5,
    startDate: null,
    simulationDate: null,
    horizonDate: null,
    reveal: null,
    ...overrides,
  }
}

/**
 * A Blind Simulation as its Player sees it: Instrument 17 bought on session
 * 1 with a Rationale, priced rebased, nothing dated.
 */
export function blindStored(overrides: Partial<Simulation> = {}, reveal?: StoredSimulation['reveal']): StoredSimulation {
  return {
    simulation: simulationFixture(overrides),
    portfolio: {
      sessionsElapsed: 5,
      date: null,
      currency: 'EUR',
      capital: 10000,
      cash: 9000,
      totalValue: 10200,
      totalReturnPct: 0.02,
      performanceIndex: 102,
      holdings: [
        {
          instrument: 'Instrument 17',
          symbol: null,
          name: null,
          units: 8.5,
          price: 141.18,
          cost: 1000,
          value: 1200,
          weight: 1,
          unrealizedGain: 200,
          unrealizedGainPct: 0.2,
        },
      ],
    },
    transactions: [
      { id: 1, kind: 'deposit', session: 0, date: null, instrument: null, units: null, price: null, fees: null, amount: 10000, rationale: null },
      {
        id: 2,
        kind: 'buy',
        session: 1,
        date: null,
        instrument: 'Instrument 17',
        units: 8.5,
        price: 117.53,
        fees: 1,
        amount: 1000,
        rationale: 'Strong momentum, RSI turning up',
      },
    ],
    performance: [0, 1, 2, 3, 4, 5].map((session) => ({
      session,
      date: null,
      performanceIndex: 100 + session * 0.4,
      totalValue: 10000 + session * 40,
    })),
    reveal,
  }
}

/** The Reveal of `blindStored`: Instrument 17 was ACME, session 1 was 2019-06-04. */
export const REVEAL: RevealReady = {
  status: 'ready',
  statements: ['Scored on total return.', 'Benchmark: price return.'],
  methodVersion: 1,
  instrumentsBought: 1,
  startDate: '2019-06-03',
  endDate: '2019-06-10',
  benchmark: { alias: 'Benchmark A', symbol: '^GSPC', name: 'S&P 500' },
  sessions: ['2019-06-03', '2019-06-04', '2019-06-05', '2019-06-06', '2019-06-07', '2019-06-10'].map((date, session) => ({
    session,
    date,
  })),
  player: { totalReturn: 0.02, index: [100, 100.4, 100.8, 101.2, 101.6, 102] },
  baselines: [
    { kind: 'benchmark', measure: 'price_return', applicable: true, score: { totalReturn: 0.01, index: [100, 100.2, 100.4, 100.6, 100.8, 101] }, excessReturn: 0.01 },
    {
      kind: 'equal_weight_universe',
      measure: 'total_return',
      applicable: true,
      score: { totalReturn: 0.03, index: [100, 100.6, 101.2, 101.8, 102.4, 103] },
      excessReturn: -0.01,
    },
    { kind: 'top_vigor', measure: 'total_return', applicable: false, score: null, excessReturn: null },
  ],
  instruments: [{ alias: 'Instrument 17', symbol: 'ACME', name: 'Acme Corp' }],
}

export const TRAINING_RECORD: TrainingRecord = {
  players: [
    {
      player: { apiKeyId: null, name: null, revoked: false },
      horizons: [
        {
          horizonMonths: 3,
          reveals: 2,
          failed: 1,
          averageTotalReturn: 0.06,
          baselines: [
            { kind: 'benchmark', measure: 'price_return', scored: 2, averageExcessReturn: 0.015, beaten: 1, beatRate: 0.5 },
            { kind: 'equal_weight_universe', measure: 'total_return', scored: 2, averageExcessReturn: 0.005, beaten: 1, beatRate: 0.5 },
            { kind: 'top_vigor', measure: 'total_return', scored: 1, averageExcessReturn: 0.01, beaten: 1, beatRate: 1 },
          ],
          simulations: [
            { simulationId: 9, mode: 'blind', status: 'reveal_failed', totalReturn: null, baselines: [], failure: "The Reveal couldn't be computed" },
          ],
        },
      ],
    },
    { player: { apiKeyId: 4, name: 'Old agent', revoked: true }, horizons: [] },
  ],
}
