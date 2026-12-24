import { Decimal } from '../../shared/Decimal'
import type { RevealReady, Simulation, TrainingRecord } from '../types'
import type { StoredSimulation } from './InMemorySimulationRepository'

const D = (v: number) => Decimal.from(v)

/** A Simulation's settings, Blind and running unless overridden. */
export function simulationFixture(overrides: Partial<Simulation> = {}): Simulation {
  return {
    id: 1,
    mode: 'blind',
    status: 'active',
    player: { kind: 'user', apiKeyId: null, selectionRuleId: null, name: null },
    horizonMonths: 3,
    benchmark: 'Benchmark A',
    currency: 'EUR',
    capital: D(10000),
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
      capital: D(10000),
      cash: D(9000),
      availableCash: D(9000),
      totalValue: D(10200),
      totalReturnPct: 0.02,
      performanceIndex: 102,
      holdings: [
        {
          instrument: 'Instrument 17',
          symbol: null,
          name: null,
          units: D(8.5),
          price: D(141.18),
          cost: D(1000),
          value: D(1200),
          weight: 1,
          unrealizedGain: D(200),
          unrealizedGainPct: 0.2,
        },
      ],
      pendingOrders: [
        {
          id: 5,
          side: 'sell',
          instrument: 'Instrument 17',
          amount: null,
          units: null,
          fraction: 0.5,
          rationale: 'Taking half off after the run-up',
          status: 'pending',
          placedSession: 5,
          placedDate: null,
          note: null,
        },
      ],
    },
    transactions: [
      { id: 1, kind: 'deposit', session: 0, date: null, instrument: null, units: null, price: null, fees: null, amount: D(10000), rationale: null },
      {
        id: 2,
        kind: 'buy',
        session: 1,
        date: null,
        instrument: 'Instrument 17',
        units: D(8.5),
        price: D(117.53),
        fees: D(1),
        amount: D(1000),
        rationale: 'Strong momentum, RSI turning up',
      },
    ],
    performance: [0, 1, 2, 3, 4, 5].map((session) => ({
      session,
      date: null,
      performanceIndex: 100 + session * 0.4,
      totalValue: D(10000 + session * 40),
    })),
    reveal,
  }
}

/** The Reveal of `blindStored`: Instrument 17 was ACME, session 1 was 2019-06-04. */
export const REVEAL: RevealReady = {
  status: 'ready',
  currency: 'EUR',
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
  orders: [
    {
      id: 4,
      side: 'buy',
      status: 'filled',
      instrument: { alias: 'Instrument 17', symbol: 'ACME', name: 'Acme Corp' },
      placedSession: 0,
      placedDate: '2019-06-03',
      filledDate: '2019-06-04',
      amount: D(1000),
      units: D(20.8),
      price: D(48),
      total: D(1000),
      rationale: 'Strong momentum, RSI turning up',
      note: null,
    },
    {
      id: 6,
      side: 'buy',
      status: 'unfilled',
      instrument: { alias: 'Instrument 17', symbol: 'ACME', name: 'Acme Corp' },
      placedSession: 4,
      placedDate: '2019-06-07',
      filledDate: null,
      amount: D(5000),
      units: null,
      price: null,
      total: null,
      rationale: 'Adding on the pullback',
      note: 'No session to fill at before the Horizon',
    },
  ],
}

export const TRAINING_RECORD: TrainingRecord = {
  players: [
    {
      player: { kind: 'user', apiKeyId: null, selectionRuleId: null, name: null, revoked: false, deleted: false },
      horizons: [
        {
          horizonMonths: 3,
          methodVersion: 1,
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
    {
      player: { kind: 'agent', apiKeyId: 4, selectionRuleId: null, name: 'Old agent', revoked: true, deleted: false },
      horizons: [],
    },
  ],
}
