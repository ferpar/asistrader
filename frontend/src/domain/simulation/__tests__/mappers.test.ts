import { describe, expect, it } from 'vitest'
import { mapPerformance, mapReveal, mapSimulation, mapTrainingRecord, mapTransaction } from '../mappers'
import type { SimulationDTO, SimulationRevealResponse } from '../../../types/simulation'

const simulationDto: SimulationDTO = {
  id: 3,
  mode: 'named',
  status: 'revealed',
  player: { api_key_id: 7, name: 'Claude' },
  horizon_months: 6,
  benchmark: '^GSPC',
  currency: 'EUR',
  capital: 10000,
  fee: 0.001,
  sessions_elapsed: 126,
  start_date: '2019-06-03',
  simulation_date: '2019-12-03',
  horizon_date: '2019-12-03',
  radar: 'ready',
  reveal: {
    total_return: 0.1,
    baselines: [
      { kind: 'benchmark', measure: 'price_return', applicable: true, total_return: 0.06, excess_return: 0.04 },
      { kind: 'top_vigor', measure: 'total_return', applicable: false, total_return: null, excess_return: null },
    ],
  },
}

const revealDto: SimulationRevealResponse = {
  simulation_id: 3,
  status: 'ready',
  failure: null,
  mode: 'blind',
  scored_on: 'total_return',
  statements: ['Scored on total return.'],
  method_version: 1,
  instruments_bought: 1,
  currency: 'EUR',
  capital: 10000,
  fee: 0.001,
  start_date: '2019-06-03',
  end_date: '2019-06-04',
  benchmark: { alias: 'Benchmark A', symbol: '^GSPC', name: 'S&P 500' },
  sessions: [
    { session: 0, date: '2019-06-03' },
    { session: 1, date: '2019-06-04' },
  ],
  player: { total_return: 0.02, index: [100, 102] },
  baselines: [
    {
      kind: 'benchmark',
      measure: 'price_return',
      applicable: true,
      members: ['^GSPC'],
      filled: ['^GSPC'],
      score: { total_return: 0.01, index: [100, 101] },
      excess_return: 0.01,
    },
  ],
  instruments: [{ alias: 'Instrument 17', symbol: 'ACME', name: 'Acme Corp' }],
  orders: [],
}

describe('simulation mappers', () => {
  it('maps a Simulation with its Player and its revealed scores', () => {
    const simulation = mapSimulation(simulationDto)
    expect(simulation.player).toEqual({ apiKeyId: 7, name: 'Claude' })
    expect(simulation.horizonMonths).toBe(6)
    expect(simulation.sessionsElapsed).toBe(126)
    expect(simulation.reveal?.totalReturn).toBe(0.1)
    expect(simulation.reveal?.baselines[0]).toEqual({
      kind: 'benchmark',
      measure: 'price_return',
      applicable: true,
      totalReturn: 0.06,
      excessReturn: 0.04,
    })
    expect(simulation.reveal?.baselines[1].applicable).toBe(false)
  })

  it('maps a Simulation not revealed yet without scores', () => {
    expect(mapSimulation({ ...simulationDto, status: 'active', reveal: null }).reveal).toBeNull()
  })

  it('maps a Transaction with its Rationale and session', () => {
    expect(
      mapTransaction({
        id: 2,
        kind: 'buy',
        session: 1,
        date: null,
        instrument: 'Instrument 17',
        units: 8.5,
        price: 117.5,
        fees: 1,
        amount: 1000,
        rationale: 'Strong',
        order_id: 4,
      }),
    ).toEqual({
      id: 2,
      kind: 'buy',
      session: 1,
      date: null,
      instrument: 'Instrument 17',
      units: 8.5,
      price: 117.5,
      fees: 1,
      amount: 1000,
      rationale: 'Strong',
    })
  })

  it('maps the Performance Index points', () => {
    expect(
      mapPerformance({
        simulation_id: 3,
        currency: 'EUR',
        points: [{ session: 0, date: null, performance_index: 100, total_value: 10000 }],
      }),
    ).toEqual([{ session: 0, date: null, performanceIndex: 100, totalValue: 10000 }])
  })

  it('maps a ready Reveal with its disclosures', () => {
    const reveal = mapReveal(revealDto)
    expect(reveal.status).toBe('ready')
    if (reveal.status !== 'ready') return
    expect(reveal.benchmark.symbol).toBe('^GSPC')
    expect(reveal.sessions[1]).toEqual({ session: 1, date: '2019-06-04' })
    expect(reveal.player.index).toEqual([100, 102])
    expect(reveal.baselines[0].score?.totalReturn).toBe(0.01)
    expect(reveal.instruments[0]).toEqual({ alias: 'Instrument 17', symbol: 'ACME', name: 'Acme Corp' })
  })

  it('maps a pending and a failed Reveal', () => {
    const empty = { ...revealDto, start_date: null, end_date: null, benchmark: null, player: null, sessions: [] }
    expect(mapReveal({ ...empty, status: 'pending' })).toEqual({ status: 'pending' })
    expect(mapReveal({ ...empty, status: 'failed', failure: 'No bars' })).toEqual({ status: 'failed', failure: 'No bars' })
  })

  it('maps the Training Record per Player and Horizon', () => {
    const record = mapTrainingRecord({
      players: [
        {
          player: { api_key_id: 4, name: 'Old agent', revoked: true },
          horizons: [
            {
              horizon_months: 3,
              reveals: 1,
              failed: 0,
              average_total_return: 0.03,
              baselines: [
                { kind: 'benchmark', measure: 'price_return', scored: 1, average_excess_return: 0.01, beaten: 1, beat_rate: 1 },
              ],
              simulations: [
                { simulation_id: 2, mode: 'named', status: 'revealed', total_return: 0.03, baselines: [], failure: null },
              ],
            },
          ],
        },
      ],
    })
    const [player] = record.players
    expect(player.player).toEqual({ apiKeyId: 4, name: 'Old agent', revoked: true })
    expect(player.horizons[0].baselines[0]).toEqual({
      kind: 'benchmark',
      measure: 'price_return',
      scored: 1,
      averageExcessReturn: 0.01,
      beaten: 1,
      beatRate: 1,
    })
    expect(player.horizons[0].simulations[0].simulationId).toBe(2)
  })
})
