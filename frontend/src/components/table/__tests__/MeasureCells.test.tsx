import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import { buildTickerIndicators } from '../../../domain/radar/indicatorBuild'
import type { DatedClose } from '../../../domain/radar/types'
import { signClass } from '../../portfolio/signClass'
import { MeasureCells, MeasureHeaders } from '../MeasureCells'
import { MEASURE_COLUMNS } from '../measureColumns'

/** A steady climb: every return and slope positive, RSI 100 (overbought). */
function climbing(n = 300): DatedClose[] {
  const start = Date.UTC(2024, 0, 1)
  return Array.from({ length: n }, (_, i) => ({
    date: new Date(start + i * 86_400_000).toISOString().slice(0, 10),
    close: 100 + i,
    adjClose: 100 + i,
  }))
}

const sort = { terms: [], toggle: () => {}, priorityOf: () => 0, dirOf: () => null }

function renderRow(cells: React.ReactNode) {
  render(
    <table>
      <thead>
        <tr>
          <MeasureHeaders sort={sort} />
        </tr>
      </thead>
      <tbody>
        <tr>{cells}</tr>
      </tbody>
    </table>,
  )
  const headers = screen.getAllByRole('columnheader')
  const tds = screen.getAllByRole('cell')
  return (label: string) => tds[headers.findIndex((h) => h.textContent === label)]
}

describe('MeasureCells', () => {
  it('colours each cell by its measure: sign, RSI zone, or not at all', () => {
    const cell = renderRow(<MeasureCells indicators={buildTickerIndicators('UP', climbing(), null)} />)
    const pos = signClass(1)
    const neg = signClass(-1)
    for (const label of ['Momentum', 'r1M', 'r3M', 'r6M', 'r1Y', 'LR50 %/d', 'Trend %/yr']) {
      expect(cell(label).className).toContain(pos)
    }
    expect(cell('RSI').className).toContain(neg) // 100: overbought
    for (const label of ['Bullish', 'LR50 R²']) {
      expect(cell(label).className).not.toContain(pos)
      expect(cell(label).className).not.toContain(neg)
    }
  })

  it('shows the empty text and why, for an instrument not measured yet', () => {
    const cell = renderRow(<MeasureCells indicators={undefined} emptyText="…" emptyTitle="Measuring…" />)
    for (const c of MEASURE_COLUMNS) {
      expect(cell(c.label).textContent).toBe('…')
      expect(cell(c.label).title).toBe('Measuring…')
    }
  })
})

describe('MeasureHeaders', () => {
  it('reads "Trend %/yr" (not TIR), with a tooltip saying what it is', () => {
    renderRow(<MeasureCells indicators={undefined} />)
    expect(screen.queryByRole('columnheader', { name: /^TIR/ })).toBeNull()
    const trend = screen.getByRole('columnheader', { name: 'Trend %/yr' })
    expect(trend.title).toMatch(/^Trend Rate: the 50-day linear regression slope/)
  })
})
