import { beforeEach, describe, expect, it } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'
import { Decimal } from '../../../domain/shared/Decimal'
import type { PortfolioSummary } from '../../../domain/portfolio/types'
import { PayoutSimulationSection } from '../PayoutSimulationSection'

function summaryWith(xirr: number | null): PortfolioSummary {
  return {
    currency: 'USD',
    asOf: new Date(2026, 11, 27, 12),
    invested: Decimal.from(600),
    portfolioValue: Decimal.from(700),
    unrealizedGain: Decimal.from(100),
    unrealizedGainPct: 0.1667,
    realizedGain: Decimal.from(0),
    totalGain: Decimal.from(100),
    holdings: [],
    weightedDaysOpen: 200,
    simpleTir: null,
    xirr,
    assetClasses: [],
    cash: Decimal.from(300),
    implicitFunding: Decimal.from(0),
    totalValue: Decimal.from(1000),
    closedLots: [],
    deposits: Decimal.from(0),
    withdrawals: Decimal.from(0),
  }
}

function open(summary: PortfolioSummary) {
  render(<PayoutSimulationSection summary={summary} />)
  fireEvent.click(screen.getByRole('button', { name: /Payout Simulation/ }))
}

const kpi = (label: string) => (screen.getByText(label).parentElement as HTMLElement).textContent

describe('PayoutSimulationSection', () => {
  beforeEach(() => localStorage.clear())

  it("compounds Total Value at the Portfolio's XIRR, paying out half of each year's Gain by default", () => {
    open(summaryWith(0.1))

    expect(screen.getByLabelText('Yearly rate in percent')).toHaveValue(10)
    expect(kpi('Total Value today')).toContain('$1,000')
    // Half the Gain reinvested compounds at 5%; the comparison at the full 10%.
    expect(kpi('Final value with Payouts')).toContain('$1,629')
    expect(kpi('Final value without Payouts')).toContain('$2,594')
    expect(kpi('What the Payouts cost')).toContain('$965')
    expect(screen.getAllByRole('row')).toHaveLength(11) // header + 10 years
    expect(screen.getByText('2036-12-27')).toBeInTheDocument()
  })

  it('pays nothing out at a Payout Ratio of 0', () => {
    open(summaryWith(0.1))

    fireEvent.change(screen.getByLabelText('Payout Ratio in percent'), { target: { value: '0' } })

    expect(kpi('Paid out in 10 years')).toContain('$0')
    expect(kpi('Final value with Payouts')).toContain('$2,594')
  })

  it('asks for a rate when the Portfolio has no XIRR, and simulates the one typed', () => {
    open(summaryWith(null))

    expect(screen.getByText(/no XIRR to start from/)).toBeInTheDocument()
    expect(screen.queryByRole('table')).not.toBeInTheDocument()

    fireEvent.change(screen.getByLabelText('Yearly rate in percent'), { target: { value: '10' } })

    expect(kpi('Final value without Payouts')).toContain('$2,594')
  })

  it("doesn't prefill an XIRR too extreme to compound", () => {
    open(summaryWith(1500))

    expect(screen.getByLabelText('Yearly rate in percent')).toHaveValue(null)
    expect(screen.getByText(/too extreme to compound/)).toBeInTheDocument()
    expect(screen.queryByRole('table')).not.toBeInTheDocument()
  })

  it('goes back to the XIRR after a rate of its own', () => {
    open(summaryWith(0.1))

    fireEvent.change(screen.getByLabelText('Yearly rate in percent'), { target: { value: '20' } })
    expect(kpi('Final value without Payouts')).toContain('$6,192')

    fireEvent.click(screen.getByRole('button', { name: /Use XIRR/ }))

    expect(screen.getByLabelText('Yearly rate in percent')).toHaveValue(10)
    expect(kpi('Final value without Payouts')).toContain('$2,594')
  })
})
