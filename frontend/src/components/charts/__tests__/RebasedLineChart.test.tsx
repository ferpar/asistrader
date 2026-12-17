import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import { RebasedLineChart, type LevelSeries } from '../RebasedLineChart'

const series: LevelSeries[] = [
  {
    key: 'index',
    label: 'Index',
    color: 'var(--series-1)',
    points: [
      { date: '2026-01-02', value: 50 },
      { date: '2026-01-05', value: 55 },
    ],
  },
]

describe('RebasedLineChart', () => {
  it('shows the note alongside the rebasing note', () => {
    render(<RebasedLineChart series={series} title="Performance Index" note="Tracks gains." />)
    expect(screen.getByText(/Tracks gains\. Rebased to 100 on 2026-01-02/)).toBeTruthy()
  })

  it('shows only the rebasing note without one', () => {
    render(<RebasedLineChart series={series} title="Basket Index" />)
    const caption = screen.getByText(/Rebased to 100 on 2026-01-02/)
    expect(caption.textContent).toBe('Rebased to 100 on 2026-01-02, the first day every series has data.')
  })
})
