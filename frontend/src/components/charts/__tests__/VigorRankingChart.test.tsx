import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { fireEvent, render, screen, within } from '@testing-library/react'
import { VigorRankingChart } from '../VigorRankingChart'
import { historyOf } from '../../../domain/vigor/testing/fixtures'

const DATES = ['2026-12-15', '2026-12-16', '2026-12-17']

/** 12 Baskets, `B1` ranked 1 today … `B12` ranked 12, plus a Benchmark ranked 13;
 * until today the order was the reverse, so the 20-day average puts B12 first. */
const HISTORY = historyOf(DATES, [
  ...Array.from({ length: 12 }, (_, i) => ({ key: String(i + 1), name: `B${i + 1}`, rank: [12 - i, 12 - i, i + 1] })),
  { key: '^GSPC', kind: 'benchmark' as const, name: 'S&P 500', rank: [13, 13, 13] },
])

function renderChart(storageKey = 'bcr') {
  return render(
    <VigorRankingChart
      history={HISTORY}
      loading={false}
      error={null}
      title="BCR"
      storageKey={storageKey}
      emptyText="Nothing ranked."
    />,
  )
}

const names = () => within(screen.getByRole('group', { name: 'Series' })).getAllByRole('button')
const label = (name: string) => screen.getByTitle(new RegExp(`^${name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}:`))

beforeEach(() => localStorage.clear())
afterEach(() => localStorage.clear())

describe('VigorRankingChart', () => {
  it("shows the top 10 by today's rank, and the rest on show more", () => {
    renderChart()
    expect(names().map((b) => b.textContent)).toEqual(
      Array.from({ length: 10 }, (_, i) => `${i + 1}B${i + 1}`),
    )
    fireEvent.click(screen.getByRole('button', { name: 'Show more (3)' }))
    expect(names()).toHaveLength(13)
    expect(screen.getByRole('button', { name: /S&P 500/ })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Show top 10' }))
    expect(names()).toHaveLength(10)
  })

  it('highlights and un-highlights several names', () => {
    const { container } = renderChart()
    fireEvent.click(label('B2'))
    fireEvent.click(label('B5'))
    expect(label('B2')).toHaveAttribute('aria-pressed', 'true')
    expect(label('B5')).toHaveAttribute('aria-pressed', 'true')
    expect(container.querySelector('[data-series="basket:2"]')).toHaveAttribute('data-emphasis', 'highlighted')
    expect(container.querySelector('[data-series="basket:1"]')).toHaveAttribute('data-emphasis', 'dimmed')

    fireEvent.click(label('B2'))
    expect(label('B2')).toHaveAttribute('aria-pressed', 'false')
    fireEvent.click(screen.getByRole('button', { name: 'Clear highlight' }))
    expect(container.querySelector('[data-series="basket:5"]')).toHaveAttribute('data-emphasis', 'normal')
  })

  it('remembers the window and ordering per chart', () => {
    const { unmount } = renderChart('bcr')
    const order = screen.getByRole('group', { name: 'Order' })
    const windows = screen.getByRole('group', { name: 'Window' })
    expect(within(windows).getByRole('button', { name: '3M' })).toHaveAttribute('aria-pressed', 'true')
    fireEvent.click(within(windows).getByRole('button', { name: '1Y' }))
    fireEvent.click(within(order).getByRole('button', { name: '20-day average' }))
    expect(localStorage.getItem('asistrader:vigor-ranking:bcr:window')).toBe('1Y')
    expect(localStorage.getItem('asistrader:vigor-ranking:bcr:order')).toBe('ma20')
    unmount()

    renderChart('bcr')
    expect(screen.getByRole('button', { name: '1Y' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('button', { name: '20-day average' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByText(/ordered by their 20-day average rank/)).toBeInTheDocument()
  })

  it("doesn't share choices with the other chart", () => {
    localStorage.setItem('asistrader:vigor-ranking:bcr:window', '1M')
    renderChart('ttrr')
    expect(screen.getByRole('button', { name: '3M' })).toHaveAttribute('aria-pressed', 'true')
  })

  it('orders the names by the 20-day average when asked', () => {
    renderChart()
    fireEvent.click(screen.getByRole('button', { name: '20-day average' }))
    // B12 averages (1 + 1 + 12) / 3 over these 3 days, B1 (12 + 12 + 1) / 3.
    expect(names()[0].textContent).toBe('12B12')
    expect(names()[9].textContent).toBe('3B3')
  })

  it('gives the full name in the title, for names truncated at phone width', () => {
    renderChart()
    expect(label('B1')).toHaveAttribute('title', 'B1: rank 1 today, 8.3 on 20-day average')
  })

  it('shows every series with its own ranks, and no count, without a subset', () => {
    renderChart()
    expect(names()[0].textContent).toBe('1B1')
    expect(screen.queryByText(/^Showing \d+ of/)).not.toBeInTheDocument()
  })

  it('shows only a subset, re-ranked among itself, and says how many of all it shows', () => {
    render(
      <VigorRankingChart
        history={HISTORY}
        loading={false}
        error={null}
        title="BCR"
        storageKey="bcr"
        emptyText="Nothing ranked."
        subset={new Set(['basket:5', 'basket:3', 'benchmark:^GSPC'])}
      />,
    )
    expect(names().map((b) => b.textContent)).toEqual(['1B3', '2B5', '3S&P 500'])
    expect(screen.getByText('Showing 3 of 13, ranked among themselves')).toBeInTheDocument()
  })

  it('says nothing is left to rank when the subset is empty', () => {
    render(
      <VigorRankingChart
        history={HISTORY}
        loading={false}
        error={null}
        title="BCR"
        storageKey="bcr"
        emptyText="Nothing ranked."
        subset={new Set()}
      />,
    )
    expect(screen.getByText('Nothing to rank among the filtered series.')).toBeInTheDocument()
    expect(screen.getByText('Showing 0 of 13, ranked among themselves')).toBeInTheDocument()
  })

  it('shows the empty text without a ranking', () => {
    render(
      <VigorRankingChart
        history={historyOf([])}
        loading={false}
        error={null}
        title="TTRR"
        storageKey="ttrr"
        emptyText="Nothing ranked."
      />,
    )
    expect(screen.getByText('Nothing ranked.')).toBeInTheDocument()
  })
})
