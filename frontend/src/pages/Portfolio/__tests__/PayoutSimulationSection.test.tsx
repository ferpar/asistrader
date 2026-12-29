import { beforeEach, describe, expect, it } from 'vitest'
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { Decimal } from '../../../domain/shared/Decimal'
import type { PortfolioSummary } from '../../../domain/portfolio/types'
import { PayoutSimulationSection } from '../PayoutSimulationSection'

function summaryWith(xirr: number | null, totalValue = 250_000): PortfolioSummary {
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
    totalValue: Decimal.from(totalValue),
    closedLots: [],
    deposits: Decimal.from(0),
    withdrawals: Decimal.from(0),
  }
}

function open(summary: PortfolioSummary) {
  render(<PayoutSimulationSection summary={summary} />)
  const toggle = screen.getByRole('button', { name: /Payout Simulation/ })
  if (toggle.getAttribute('aria-expanded') !== 'true') fireEvent.click(toggle)
}

const kpi = (label: string) => screen.getByText(label, { selector: 'span' }).parentElement?.textContent
const type = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } })

/** The cells of the row with that name. */
function row(name: string) {
  const header = screen.getByRole('rowheader', { name })
  return within(header.closest('tr') as HTMLElement)
    .getAllByRole('cell')
    .map((c) => c.textContent)
}

describe('PayoutSimulationSection', () => {
  beforeEach(() => localStorage.clear())

  it("opens on the spreadsheet's rule with the Portfolio's Total Value and XIRR", () => {
    open(summaryWith(0.4))

    expect(screen.getByLabelText('Investment in USD')).toHaveValue(250000)
    expect(screen.getByLabelText('Yearly rate in percent')).toHaveValue(40)
    expect(screen.getByLabelText('10-year bond rate in percent')).toHaveValue(4)
    expect(screen.getByLabelText('Payout Ratio in percent')).toHaveValue('60')
    expect(screen.getByRole('button', { name: 'Same every year' })).toHaveAttribute('aria-pressed', 'true')

    expect(kpi('Return per year')).toContain('$100,000')
    expect(kpi('Cash Out per month')).toContain('$5,000')
    expect(kpi('Cash Out per year')).toContain('$60,000')
    expect(kpi('Cashed out in 10 years')).toContain('$600,000')
    expect(kpi('Left after 10 years')).toContain('$3,042,547')
    expect(kpi('Without Cash Out')).toContain('$7,231,366')
  })

  it('lays the years across, a block without Cash Out and one with it', () => {
    open(summaryWith(0.4))

    expect(screen.getAllByRole('columnheader').slice(1).map((c) => c.textContent)).toEqual(
      Array.from({ length: 11 }, (_, n) => `Year ${n}`),
    )
    expect(screen.getByRole('columnheader', { name: 'Year 10' })).toHaveAttribute('title', 'Ends 2036-12-27')
    expect(row('Total Value').slice(0, 3)).toEqual(['$250,000', '$350,000', '$490,000'])
    expect(row('Gain').slice(0, 3)).toEqual(['—', '$100,000', '$140,000'])
    expect(row('Cash Out').slice(0, 3)).toEqual(['—', '$60,000', '$60,000'])
    expect(row('Total Value, before Cash Out').slice(0, 3)).toEqual(['$250,000', '$350,000', '$406,000'])
    expect(row('Reinvested Gain').slice(0, 3)).toEqual(['—', '$40,000', '$56,000'])
  })

  it("shows the present values of the first year's income", () => {
    open(summaryWith(0.4))

    expect(row('Perpetual PV')[0]).toBe('$2,500,000')
    expect(row('Discounted PV')[0]).toBe('$811,090')
    expect(row('Perpetual PV, reinvested')[0]).toBe('$1,000,000')
    expect(row('Discounted PV, reinvested')[0]).toBe('$324,436')
    expect(row('Perpetual PV, cashed out')[0]).toBe('$1,500,000')
    expect(row('Discounted PV, cashed out')[0]).toBe('$486,654')
  })

  it("shares each year's gain when switched, with the same present values", () => {
    open(summaryWith(0.4))

    fireEvent.click(screen.getByRole('button', { name: "Share of each year's gain" }))

    expect(row('Cash Out').slice(1, 3)).toEqual(['$60,000', '$69,600'])
    expect(kpi('Cash Out per month, year 1')).toContain('$5,000')
    expect(row('Perpetual PV, cashed out')[0]).toBe('$1,500,000')
  })

  it('simulates an investment and a rate of its own, and goes back to the Portfolio\'s', () => {
    open(summaryWith(0.4))

    type('Investment in USD', '1000')
    type('Yearly rate in percent', '10')
    expect(kpi('Without Cash Out')).toContain('$2,594')

    fireEvent.click(screen.getByRole('button', { name: /Use Total Value/ }))
    fireEvent.click(screen.getByRole('button', { name: /Use XIRR/ }))
    expect(kpi('Without Cash Out')).toContain('$7,231,366')
  })

  it('remembers the bond rate, the Payout Ratio and the rule, but not the investment or the rate', () => {
    open(summaryWith(0.4))
    type('Investment in USD', '1000')
    type('Yearly rate in percent', '10')
    type('10-year bond rate in percent', '5')
    type('Payout Ratio in percent', '30')
    fireEvent.click(screen.getByRole('button', { name: "Share of each year's gain" }))
    cleanup()

    open(summaryWith(0.2, 500))

    expect(screen.getByLabelText('Investment in USD')).toHaveValue(500)
    expect(screen.getByLabelText('Yearly rate in percent')).toHaveValue(20)
    expect(screen.getByLabelText('10-year bond rate in percent')).toHaveValue(5)
    expect(screen.getByLabelText('Payout Ratio in percent')).toHaveValue('30')
    expect(screen.getByRole('button', { name: "Share of each year's gain" })).toHaveAttribute('aria-pressed', 'true')
  })

  it('leaves only the present values out without a valid bond rate, and keeps the last valid one', () => {
    open(summaryWith(0.4))
    type('10-year bond rate in percent', '5')
    type('10-year bond rate in percent', '')

    expect(row('Perpetual PV')[0]).toBe('—')
    expect(row('Discounted PV, cashed out')[0]).toBe('—')
    expect(kpi('Left after 10 years')).toContain('$3,042,547')

    cleanup()
    open(summaryWith(0.4))
    expect(screen.getByLabelText('10-year bond rate in percent')).toHaveValue(5)
  })

  it('cashes nothing out at a losing rate, with no present values', () => {
    open(summaryWith(-0.1))

    expect(kpi('Cashed out in 10 years')).toContain('$0')
    expect(row('Perpetual PV')[0]).toBe('—')
    expect(row('Perpetual PV, cashed out')[0]).toBe('—')
  })

  it('asks for a rate when the Portfolio has no XIRR, and simulates the one typed', () => {
    open(summaryWith(null))

    expect(screen.getByText(/no XIRR to start from/)).toBeInTheDocument()
    expect(screen.queryByRole('table')).not.toBeInTheDocument()

    type('Yearly rate in percent', '40')

    expect(kpi('Without Cash Out')).toContain('$7,231,366')
  })

  it("doesn't prefill an XIRR too extreme to compound", () => {
    open(summaryWith(1500))

    expect(screen.getByLabelText('Yearly rate in percent')).toHaveValue(null)
    expect(screen.getByText(/too extreme to compound/)).toBeInTheDocument()
    expect(screen.queryByRole('table')).not.toBeInTheDocument()
  })

  it('asks for an investment when the Portfolio is empty', () => {
    open(summaryWith(0.4, 0))

    expect(screen.getByText(/Type an investment above 0/)).toBeInTheDocument()
    expect(screen.queryByRole('table')).not.toBeInTheDocument()
  })
})
