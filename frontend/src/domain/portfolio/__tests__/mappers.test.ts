import { describe, expect, it } from 'vitest'
import { mapHistory, mapSummary, mapTransaction } from '../mappers'
import type { PortfolioHistoryDTO, PortfolioSummaryDTO } from '../../../types/portfolio'

const summaryDto: PortfolioSummaryDTO = {
  currency: 'EUR',
  as_of: '2026-01-05',
  invested: 600,
  portfolio_value: 720,
  unrealized_gain: 120,
  unrealized_gain_pct: 0.2,
  realized_gain: 80,
  total_gain: 200,
  holdings: [],
  weighted_days_open: 10,
  simple_tir: null,
  xirr: null,
  asset_classes: [],
  cash: 480,
  implicit_funding: 1000,
  total_value: 1200,
  closed_lots: [
    {
      sell_transaction_id: 7,
      ticker: 'SPY',
      currency: 'USD',
      buy_date: '2026-01-02',
      sell_date: '2026-01-05',
      units: 2.5,
      buy_price: 100,
      sell_price: 132,
      cost: 250.1,
      proceeds: 330.2,
      realized_gain: 80.1,
      realized_gain_pct: 0.32,
      days_held: 3,
    },
  ],
  deposits: 300,
  withdrawals: 50,
}

describe('mapSummary', () => {
  it('carries Cash, Implicit Funding and Total Value', () => {
    const summary = mapSummary(summaryDto)
    expect(summary.cash.toNumber()).toBe(480)
    expect(summary.implicitFunding.toNumber()).toBe(1000)
    expect(summary.totalValue.toNumber()).toBe(1200)
    expect(summary.deposits.toNumber()).toBe(300)
    expect(summary.withdrawals.toNumber()).toBe(50)
  })
})

describe('mapTransaction', () => {
  it('maps a Deposit: an amount and a note, no instrument', () => {
    const tx = mapTransaction({
      id: 3,
      kind: 'deposit',
      date: '2024-01-02',
      ticker: null,
      units: null,
      price: null,
      fees: 0,
      fx_rate: null,
      amount: 1000,
      note: 'Opening',
      created_at: '2024-01-02T10:00:00Z',
    })
    expect(tx.kind).toBe('deposit')
    expect(tx.ticker).toBeNull()
    expect(tx.units).toBeNull()
    expect(tx.amount?.toNumber()).toBe(1000)
    expect(tx.note).toBe('Opening')
  })

  it('carries the Closed Lots, money and units as Decimal', () => {
    const [closed] = mapSummary(summaryDto).closedLots
    expect(closed.sellTransactionId).toBe(7)
    expect(closed.ticker).toBe('SPY')
    expect(closed.buyDate.getDate()).toBe(2)
    expect(closed.sellDate.getDate()).toBe(5)
    expect(closed.units.toString()).toBe('2.5')
    expect(closed.cost.toString()).toBe('250.1')
    expect(closed.proceeds.toString()).toBe('330.2')
    expect(closed.realizedGain.toString()).toBe('80.1')
    expect(closed.realizedGainPct).toBe(0.32)
    expect(closed.daysHeld).toBe(3)
  })
})

describe('mapHistory', () => {
  it("carries each day's Cash and Total Value", () => {
    const dto: PortfolioHistoryDTO = {
      currency: 'EUR',
      dates: ['2026-01-02', '2026-01-05'],
      invested: [1000, 600],
      portfolio_value: [1000, 720],
      cash: [0, 480],
      total_value: [1000, 1200],
      implicit_funding: [1000, 1000],
      unrealized_gain: [0, 120],
      unrealized_gain_pct: [0, 0.2],
      realized_gain: [0, 80],
      total_gain: [0, 200],
      weighted_days_open: [0, 3],
      performance_index: [100, 120],
      simple_tir: [null, 24.33],
      xirr: [null, 0.18],
    }
    const { rows } = mapHistory(dto)
    expect(rows.map((r) => r.cash)).toEqual([0, 480])
    expect(rows.map((r) => r.totalValue)).toEqual([1000, 1200])
    expect(rows.map((r) => r.implicitFunding)).toEqual([1000, 1000])
  })

  it("carries each day's Simple TIR and XIRR, null where undefined", () => {
    const dto: PortfolioHistoryDTO = {
      currency: 'EUR',
      dates: ['2026-01-02', '2026-03-02'],
      invested: [1000, 1000],
      portfolio_value: [1000, 1100],
      cash: [0, 0],
      total_value: [1000, 1100],
      implicit_funding: [1000, 1000],
      unrealized_gain: [0, 100],
      unrealized_gain_pct: [0, 0.1],
      realized_gain: [0, 0],
      total_gain: [0, 100],
      weighted_days_open: [0, 59],
      performance_index: [100, 110],
      simple_tir: [null, 0.6186],
      xirr: [null, 0.8027],
    }
    const { rows } = mapHistory(dto)
    expect(rows.map((r) => r.simpleTir)).toEqual([null, 0.6186])
    expect(rows.map((r) => r.xirr)).toEqual([null, 0.8027])
  })
})
