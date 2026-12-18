import { describe, expect, it } from 'vitest'
import { mapHistory, mapSummary } from '../mappers'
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
}

describe('mapSummary', () => {
  it('carries Cash, Implicit Funding and Total Value', () => {
    const summary = mapSummary(summaryDto)
    expect(summary.cash.toNumber()).toBe(480)
    expect(summary.implicitFunding.toNumber()).toBe(1000)
    expect(summary.totalValue.toNumber()).toBe(1200)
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
      unrealized_gain: [0, 120],
      unrealized_gain_pct: [0, 0.2],
      realized_gain: [0, 80],
      total_gain: [0, 200],
      weighted_days_open: [0, 3],
      performance_index: [100, 120],
    }
    const { rows } = mapHistory(dto)
    expect(rows.map((r) => r.cash)).toEqual([0, 480])
    expect(rows.map((r) => r.totalValue)).toEqual([1000, 1200])
  })
})
