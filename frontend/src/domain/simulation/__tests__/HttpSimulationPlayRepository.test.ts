import { describe, expect, it } from 'vitest'
import { advanceRequestDTO, orderRequestDTO, startRequestDTO } from '../HttpSimulationPlayRepository'

describe('the play requests', () => {
  it('leaves unset start settings to the server, and a start date only to a Named Simulation', () => {
    expect(startRequestDTO({ mode: 'blind', horizonMonths: 3, benchmark: null, startDate: '2018-01-15' })).toEqual({
      mode: 'blind',
      horizon_months: 3,
    })
    expect(
      startRequestDTO({
        mode: 'named',
        horizonMonths: 12,
        benchmark: '^STOXX50E',
        currency: 'USD',
        capital: 5000,
        fee: 0,
        startDate: '2018-01-15',
      }),
    ).toEqual({
      mode: 'named',
      horizon_months: 12,
      benchmark: '^STOXX50E',
      currency: 'USD',
      capital: 5000,
      fee: 0,
      start_date: '2018-01-15',
    })
  })

  it('sends a Buy by amount, a Sell by units or by fraction, and no blank Rationale', () => {
    expect(orderRequestDTO({ side: 'buy', instrument: 'ACME', amount: 100, rationale: '  ' })).toEqual({
      side: 'buy',
      instrument: 'ACME',
      amount: 100,
      rationale: undefined,
    })
    expect(orderRequestDTO({ side: 'sell', instrument: 'ACME', units: 3, rationale: ' Taking profit ' })).toEqual({
      side: 'sell',
      instrument: 'ACME',
      units: 3,
      rationale: 'Taking profit',
    })
    expect(orderRequestDTO({ side: 'sell', instrument: 'Instrument 17', fraction: 0.5 })).toMatchObject({
      fraction: 0.5,
    })
  })

  it('advances by sessions, or to the Horizon', () => {
    expect(advanceRequestDTO(5)).toEqual({ sessions: 5 })
    expect(advanceRequestDTO('horizon')).toEqual({ to_horizon: true })
  })
})
