import { afterEach, beforeEach, describe, it, expect, vi } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import { RadarTickerCard } from '../RadarTickerCard'
import { buildTickerIndicators } from '../../../domain/radar/indicatorBuild'

describe('RadarTickerCard', () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['Date'], now: new Date('2026-12-23T12:00:00Z') })
  })
  afterEach(() => {
    vi.useRealTimers()
  })

  it('highlights the date of a stale Last Close', () => {
    vi.setSystemTime(new Date('2026-12-30T12:00:00Z'))
    render(
      <RadarTickerCard
        indicators={buildTickerIndicators('AAA', [{ date: '2026-12-24', close: 100 }], null)}
        ticker={null}
        trades={[]}
        liveMetrics={{}}
        isFavorite={false}
        onToggleFavorite={vi.fn()}
        onNewTrade={vi.fn()}
      />,
    )
    expect(screen.getByTitle(/Stale Last Close/).querySelector('[data-stale]')).toHaveTextContent('close 24 Dec')
  })

  it('shows the Last Close labelled with its date', () => {
    const indicators = buildTickerIndicators(
      'AAA',
      [
        { date: '2026-12-21', close: 100 },
        { date: '2026-12-22', close: 101.5 },
      ],
      null,
    )

    render(
      <RadarTickerCard
        indicators={indicators}
        ticker={null}
        trades={[]}
        liveMetrics={{}}
        isFavorite={false}
        onToggleFavorite={vi.fn()}
        onNewTrade={vi.fn()}
      />,
    )

    const lastClose = screen.getByTitle(/Last Close/)
    expect(lastClose).toHaveTextContent('101.5')
    expect(lastClose).toHaveTextContent(/close 22 Dec/)
    expect(lastClose.querySelector('[data-stale]')).toBeNull()
    // Two closes: no year to score.
    expect(within(screen.getByTestId('clean-momentum')).getByTitle('Needs a year of adjusted closes')).toHaveTextContent('-')
  })

  it("shows Clean Momentum with each window's R²", () => {
    // Flat, then up 22% in one day 15 sessions ago.
    const closes = Array.from({ length: 253 }, (_, i) => {
      const date = new Date(Date.UTC(2025, 0, 1 + i)).toISOString().slice(0, 10)
      const close = i < 238 ? 100 : 122
      return { date, close, adjClose: close }
    })
    render(
      <RadarTickerCard
        indicators={buildTickerIndicators('AAA', closes, null)}
        ticker={null}
        trades={[]}
        liveMetrics={{}}
        isFavorite={false}
        onToggleFavorite={vi.fn()}
        onNewTrade={vi.fn()}
      />,
    )

    const section = screen.getByTestId('clean-momentum')
    expect(section).toHaveTextContent('10.9%')
    expect(section).toHaveTextContent('1M0.61')
    expect(section).toHaveTextContent('1Y0.17')
    expect(within(section).getByTitle('1M trend 27.6%')).toBeInTheDocument()
  })
})
