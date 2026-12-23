import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import { RadarTickerCard } from '../RadarTickerCard'
import { buildTickerIndicators } from '../../../domain/radar/indicatorBuild'

describe('RadarTickerCard', () => {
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
  })
})
