import { describe, expect, it } from 'vitest'
import { mapPerformance, mapPortfolio, mapReveal, mapSimulation, mapTrainingRecord, mapTransaction } from '../mappers'
import type { SimulationDTO, SimulationRevealResponse } from '../../../types/simulation'
import { playerLabel } from '../types'

const simulationDto: SimulationDTO = {
  id: 3,
  mode: 'named',
  status: 'revealed',
  player: { kind: 'agent', api_key_id: 7, selection_rule_id: null, name: 'Claude' },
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
  orders: [
    {
      id: 6,
      side: 'buy',
      status: 'unfilled',
      instrument: { alias: 'Instrument 17', symbol: 'ACME', name: 'Acme Corp' },
      placed_session: 1,
      placed_date: '2019-06-04',
      filled_date: null,
      amount: 5000,
      units: null,
      price: null,
      fees: null,
      total: null,
      rationale: 'Adding',
      note: 'No session to fill at',
    },
  ],
}

describe('simulation mappers', () => {
  it('maps a Simulation with its Player and its revealed scores', () => {
    const simulation = mapSimulation(simulationDto)
    expect(simulation.player).toEqual({ kind: 'agent', apiKeyId: 7, selectionRuleId: null, name: 'Claude' })
    expect(simulation.backtest).toBeNull()
    expect(simulation.horizonMonths).toBe(6)
    expect(simulation.capital.toNumber()).toBe(10000)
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

  it('maps a Transaction with its Rationale and session, money as Decimal', () => {
    const tx = mapTransaction({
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
      })
    expect(tx).toMatchObject({ id: 2, kind: 'buy', session: 1, date: null, instrument: 'Instrument 17', rationale: 'Strong' })
    expect([tx.units?.toNumber(), tx.price?.toNumber(), tx.fees?.toNumber(), tx.amount.toNumber()]).toEqual([8.5, 117.5, 1, 1000])
  })

  it('maps the Simulated Portfolio with its pending orders and their Rationales', () => {
    const portfolio = mapPortfolio({
      simulation_id: 3,
      sessions_elapsed: 5,
      date: null,
      currency: 'EUR',
      capital: 10000,
      cash: 9000,
      available_cash: 8000,
      invested: 1000,
      portfolio_value: 1200,
      total_value: 10200,
      total_return_pct: 0.02,
      unrealized_gain: 200,
      unrealized_gain_pct: 0.2,
      realized_gain: 0,
      total_gain: 200,
      performance_index: 102,
      holdings: [],
      pending_orders: [
        {
          id: 5,
          side: 'buy',
          instrument: 'Instrument 3',
          amount: 1000,
          units: null,
          fraction: null,
          rationale: 'Breakout',
          status: 'pending',
          placed_session: 5,
          placed_date: null,
          fill: null,
          note: null,
        },
      ],
    })
    expect(portfolio.cash.toNumber()).toBe(9000)
    expect(portfolio.pendingOrders[0]).toMatchObject({ instrument: 'Instrument 3', rationale: 'Breakout', placedSession: 5 })
    expect(portfolio.pendingOrders[0].amount?.toNumber()).toBe(1000)
  })

  it('maps the Performance Index points', () => {
    expect(
      mapPerformance({
        simulation_id: 3,
        currency: 'EUR',
        points: [{ session: 0, date: null, performance_index: 100, total_value: 10000 }],
      }),
    ).toMatchObject([{ session: 0, date: null, performanceIndex: 100 }])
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
    expect(reveal.currency).toBe('EUR')
    expect(reveal.orders[0]).toMatchObject({ status: 'unfilled', rationale: 'Adding', note: 'No session to fill at', placedDate: '2019-06-04' })
    expect(reveal.orders[0].instrument.symbol).toBe('ACME')
  })

  it('maps a pending and a failed Reveal', () => {
    const empty = { ...revealDto, start_date: null, end_date: null, benchmark: null, player: null, sessions: [] }
    expect(mapReveal({ ...empty, status: 'pending' })).toEqual({ status: 'pending' })
    expect(mapReveal({ ...empty, status: 'failed', failure: 'No bars' })).toEqual({ status: 'failed', failure: 'No bars' })
  })

  it("maps a Backtest: its Player is its Selection Rule, with the rule as it ran", () => {
    const simulation = mapSimulation({
      ...simulationDto,
      player: { kind: 'selection_rule', api_key_id: null, name: 'Steepest two', selection_rule_id: 3 },
      backtest: { preset_name: 'Rising', top_n: 2, rebalance_sessions: 5 },
    })
    expect(simulation.player).toEqual({ kind: 'selection_rule', apiKeyId: null, name: 'Steepest two', selectionRuleId: 3 })
    expect(simulation.backtest).toEqual({ presetName: 'Rising', topN: 2, rebalanceSessions: 5 })
    expect(playerLabel(simulation.player)).toBe('Rule: Steepest two')
  })

  it('maps the Training Record per Player and Horizon', () => {
    const record = mapTrainingRecord({
      players: [
        {
          player: { kind: 'agent', api_key_id: 4, selection_rule_id: null, name: 'Old agent', revoked: true, deleted: false },
          horizons: [
            {
              horizon_months: 3,
              method_version: 2,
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
    expect(player.player).toEqual({
      kind: 'agent',
      apiKeyId: 4,
      selectionRuleId: null,
      name: 'Old agent',
      revoked: true,
      deleted: false,
    })
    expect(player.horizons[0].baselines[0]).toEqual({
      kind: 'benchmark',
      measure: 'price_return',
      scored: 1,
      averageExcessReturn: 0.01,
      beaten: 1,
      beatRate: 1,
    })
    expect(player.horizons[0].simulations[0].simulationId).toBe(2)
    expect(player.horizons[0].methodVersion).toBe(2)
  })
})
