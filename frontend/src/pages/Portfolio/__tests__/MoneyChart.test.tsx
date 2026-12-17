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
): PortfolioHistoryRow {
  return {
    date,
    invested,
    portfolioValue,
    unrealizedGain,
    unrealizedGainPct: invested ? unrealizedGain / invested : null,
    realizedGain,
    totalGain: unrealizedGain + realizedGain,
    weightedDaysOpen: 10,
    performanceIndex: 100,
  }
}

const rows = [row('2026-01-02', 1000, 1000, 0, 0), row('2026-01-05', 1150, 1000, 120, 30)]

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
})
