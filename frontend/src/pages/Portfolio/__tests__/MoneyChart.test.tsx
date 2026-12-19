import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent, within } from '@testing-library/react'
import { MoneyChart } from '../MoneyChart'
import type { PortfolioHistoryRow } from '../../../domain/portfolio/types'

function row(
  date: string,
  portfolioValue: number,
  invested: number,
  unrealizedGain: number,
  realizedGain: number,
  cash = 0,
  xirr: number | null = null,
  simpleTir: number | null = null,
): PortfolioHistoryRow {
  return {
    date,
    invested,
    portfolioValue,
    cash,
    totalValue: portfolioValue + cash,
    implicitFunding: 1000,
    unrealizedGain,
    unrealizedGainPct: invested ? unrealizedGain / invested : null,
    realizedGain,
    totalGain: unrealizedGain + realizedGain,
    weightedDaysOpen: 10,
    performanceIndex: 100,
    simpleTir,
    xirr,
  }
}

const rows = [row('2026-01-02', 1000, 1000, 0, 0), row('2026-01-05', 1150, 1000, 120, 30, 250)]

describe('MoneyChart', () => {
  it('plots Unrealized Gain in its own colour with a legend entry', () => {
    const { container } = render(<MoneyChart rows={rows} currency="USD" />)
    const strokes = [...container.querySelectorAll('path[fill="none"]')].map((p) => p.getAttribute('stroke'))
    expect(strokes).toContain('var(--series-4)')
    expect(new Set(strokes).size).toBe(strokes.length)
    expect(screen.getByText('Unrealized Gain')).toBeTruthy()
  })

  it("shows the day's Unrealized Gain in the tooltip", () => {
    const { container } = render(<MoneyChart rows={rows} currency="USD" />)
    const hit = container.querySelector('rect') as SVGRectElement
    vi.spyOn(hit, 'getBoundingClientRect').mockReturnValue({ left: 0, width: 100 } as DOMRect)
    fireEvent.mouseMove(hit, { clientX: 100 })
    const tooltip = screen.getByRole('tooltip')
    const unrealized = within(tooltip).getByText('Unrealized Gain').parentElement as HTMLElement
    expect(unrealized.textContent).toContain('120')
    expect(within(tooltip).getByText('Realized Gain')).toBeTruthy()
  })

  it('plots Total Value in its own colour with a legend entry', () => {
    const { container } = render(<MoneyChart rows={rows} currency="USD" />)
    const strokes = [...container.querySelectorAll('path[fill="none"]')].map((p) => p.getAttribute('stroke'))
    expect(strokes).toContain('var(--series-5)')
    expect(screen.getByText('Total Value')).toBeTruthy()
  })

  it("shows the day's Cash and Total Value in the tooltip", () => {
    const { container } = render(<MoneyChart rows={rows} currency="USD" />)
    const hit = container.querySelector('rect') as SVGRectElement
    vi.spyOn(hit, 'getBoundingClientRect').mockReturnValue({ left: 0, width: 100 } as DOMRect)
    fireEvent.mouseMove(hit, { clientX: 100 })
    const tooltip = screen.getByRole('tooltip')
    const cash = within(tooltip).getByText('Cash').parentElement as HTMLElement
    expect(cash.textContent).toContain('250')
    const totalValue = within(tooltip).getByText('Total Value').parentElement as HTMLElement
    expect(totalValue.textContent).toContain('1,400')
    const funding = within(tooltip).getByText('Implicit Funding').parentElement as HTMLElement
    expect(funding.textContent).toContain('1,000')
  })

  describe('XIRR', () => {
    const withXirr = [
      row('2026-01-02', 1000, 1000, 0, 0, 0, null, null),
      row('2026-02-02', 1050, 1000, 50, 0, 0, null, 0.58),
      row('2026-02-03', 1100, 1000, 100, 0, 0, 0.8027, 1.18),
      row('2026-02-04', 1120, 1000, 120, 0, 0, 0.95, 1.4),
    ]

    function hover(container: HTMLElement, clientX: number) {
      const hit = container.querySelector('rect') as SVGRectElement
      vi.spyOn(hit, 'getBoundingClientRect').mockReturnValue({ left: 0, width: 100 } as DOMRect)
      fireEvent.mouseMove(hit, { clientX })
      return screen.getByRole('tooltip')
    }

    it('draws it dashed, only over the days that have one', () => {
      const { container } = render(<MoneyChart rows={withXirr} currency="USD" />)
      const dashed = [...container.querySelectorAll('path[stroke-dasharray]')]
      expect(dashed).toHaveLength(1)
      expect(dashed[0].getAttribute('stroke')).toBe('var(--series-6)')
      // Two points with an XIRR: one segment starting at the first of them.
      const d = dashed[0].getAttribute('d') ?? ''
      expect(d.match(/M/g)).toHaveLength(1)
      expect(d.match(/L/g)).toHaveLength(1)
      expect(screen.getByText('XIRR')).toBeTruthy()
    })

    it('puts it on a second, right-hand % axis', () => {
      const { container } = render(<MoneyChart rows={withXirr} currency="USD" />)
      const axes = [...container.querySelectorAll('g[transform^="translate("]')].filter((g) =>
        /^translate\(\d+(\.\d+)?, 0\)$/.test(g.getAttribute('transform') ?? ''),
      )
      expect(axes).toHaveLength(2)
      const ticks = [...axes[1].querySelectorAll('text')].map((t) => t.textContent)
      expect(ticks.some((t) => t?.endsWith('%'))).toBe(true)
    })

    it('has no line, axis or legend entry while no day has one', () => {
      const { container } = render(<MoneyChart rows={rows} currency="USD" />)
      expect(container.querySelector('path[stroke-dasharray]')).toBeNull()
      expect(screen.queryByText('XIRR')).toBeNull()
    })

    it("shows the day's XIRR and Simple TIR in the tooltip", () => {
      const { container } = render(<MoneyChart rows={withXirr} currency="USD" />)
      const tooltip = hover(container, 100)
      const xirr = within(tooltip).getByText('XIRR').parentElement as HTMLElement
      expect(xirr.textContent).toContain('95.00%')
      const tir = within(tooltip).getByText('Simple TIR').parentElement as HTMLElement
      expect(tir.textContent).toContain('140.00%')
    })

    it('shows a dash for a day without an XIRR yet', () => {
      const { container } = render(<MoneyChart rows={withXirr} currency="USD" />)
      const tooltip = hover(container, 0)
      const xirr = within(tooltip).getByText('XIRR').parentElement as HTMLElement
      expect(xirr.textContent).toContain('—')
    })
  })
})
