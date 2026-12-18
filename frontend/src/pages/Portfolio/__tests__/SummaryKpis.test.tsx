import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import { Decimal } from '../../../domain/shared/Decimal'
import type { PortfolioSummary } from '../../../domain/portfolio/types'
import { SummaryKpis } from '../PortfolioDetailPage'

const summary: PortfolioSummary = {
  currency: 'USD',
  asOf: new Date(2026, 0, 5),
  invested: Decimal.from(600),
  portfolioValue: Decimal.from(720),
  unrealizedGain: Decimal.from(120),
  unrealizedGainPct: 0.2,
  realizedGain: Decimal.from(80),
  totalGain: Decimal.from(200),
  holdings: [],
  weightedDaysOpen: 10,
  simpleTir: null,
  xirr: null,
  assetClasses: [],
  cash: Decimal.from(480),
  implicitFunding: Decimal.from(1000),
  totalValue: Decimal.from(1200),
  closedLots: [],
  deposits: Decimal.from(300),
  withdrawals: Decimal.from(50),
}

function kpi(label: string): HTMLElement {
  return screen.getByText(label).parentElement as HTMLElement
}

describe('SummaryKpis', () => {
  it('shows Cash and Total Value beside Portfolio Value', () => {
    render(<SummaryKpis summary={summary} />)
    expect(kpi('Portfolio Value').textContent).toContain('$720')
    expect(kpi('Cash').textContent).toContain('$480')
    expect(kpi('Total Value').textContent).toContain('$1,200')
  })

  it('shows Implicit Funding as its own, derived figure', () => {
    render(<SummaryKpis summary={summary} />)
    const funding = kpi('Implicit Funding')
    expect(funding.textContent).toContain('$1,000')
    expect(funding.getAttribute('title')).toMatch(/derived/i)
  })

  it('shows real Deposits and Withdrawals apart from Implicit Funding', () => {
    render(<SummaryKpis summary={summary} />)
    const deposits = kpi('Deposits')
    expect(deposits.textContent).toContain('$300')
    expect(deposits.textContent).toContain('$50 withdrawn')
    expect(deposits.className).not.toBe(kpi('Implicit Funding').className)
  })
})
