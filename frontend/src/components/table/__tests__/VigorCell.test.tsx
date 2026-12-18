import { describe, expect, it } from 'vitest'
import { fireEvent, render, screen, within } from '@testing-library/react'
import { VigorCell } from '../VigorCell'
import { VIGOR_METRICS, vigorField, vigorHue } from '../vigorColumn'
import { vigorOf } from '../../../domain/vigor/testing/fixtures'
import type { Vigor } from '../../../domain/vigor/types'

function renderCell(props: Parameters<typeof VigorCell>[0]) {
  return render(
    <table>
      <tbody>
        <tr>
          <VigorCell {...props} />
        </tr>
      </tbody>
    </table>,
  )
}

/** A Vigor of 55 with the divergence missing (short history). */
const PARTIAL: Vigor = {
  score: 55,
  asOf: '2026-11-24',
  metrics: [
    { key: 'trendRate', value: 0.42, normalized: 0.5, weight: 0.3, contribution: 18.75 },
    { key: 'bullish', value: 8, normalized: 0.8, weight: 0.25, contribution: 25 },
    { key: 'divergence', value: null, normalized: null, weight: 0.2, contribution: null },
    { key: 'rsiBand', value: 0, normalized: 0.5, weight: 0.15, contribution: 9.375 },
    { key: 'change', value: -0.002, normalized: 0.15, weight: 0.1, contribution: 1.875 },
  ],
}

describe('VigorCell', () => {
  it('shows the rounded score on a red→green hue', () => {
    renderCell({ vigor: vigorOf(72.4) })
    const chip = screen.getByLabelText('Vigor 72 of 100')
    expect(chip.textContent).toBe('72')
    expect(chip.style.getPropertyValue('--vigor-hue')).toBe(String(vigorHue(72.4)))
  })

  it('shows the per-metric breakdown on hover', () => {
    renderCell({ vigor: PARTIAL })
    fireEvent.mouseEnter(screen.getByLabelText('Vigor 55 of 100'))
    const tip = screen.getByRole('tooltip')
    expect(within(tip).getByText(/Vigor 55/)).toBeTruthy()
    const rows = within(tip).getAllByRole('row').slice(1)
    expect(rows.map((r) => r.querySelector('td')!.textContent)).toEqual(
      Object.values(VIGOR_METRICS).map((m) => m.label),
    )
    const cells = (i: number) => Array.from(rows[i].querySelectorAll('td')).map((td) => td.textContent)
    expect(cells(0)).toEqual(['Trend rates', '+42.00%/yr', '50', '30%', '18.8'])
    expect(cells(1)).toEqual(['SMA structure', '8/10', '80', '25%', '25.0'])
    expect(cells(2)).toEqual(['RSI divergence', 'n/a', '—', '20%', '—'])
    expect(cells(3)).toEqual(['RSI band', 'in band', '50', '15%', '9.4'])
    fireEvent.mouseLeave(screen.getByLabelText('Vigor 55 of 100'))
    expect(screen.queryByRole('tooltip')).toBeNull()
  })

  it('says why there is no score', () => {
    const { unmount } = renderCell({ vigor: undefined, loading: true })
    expect(screen.getByRole('cell').textContent).toBe('…')
    expect(screen.getByRole('cell').title).toBe('Scoring…')
    unmount()

    renderCell({ vigor: { score: null, asOf: null, metrics: [] } })
    expect(screen.getByRole('cell').textContent).toBe('—')
    expect(screen.getByRole('cell').title).toBe('Not enough price history')
  })
})

describe('vigorColumn', () => {
  it('runs the hue from red at 0 to green at 100, clamped', () => {
    expect(vigorHue(0)).toBe(0)
    expect(vigorHue(50)).toBe(60)
    expect(vigorHue(100)).toBe(120)
    expect(vigorHue(-5)).toBe(0)
    expect(vigorHue(130)).toBe(120)
  })

  it('reads divergence and RSI band in words', () => {
    expect(VIGOR_METRICS.divergence.format(0)).toBe('none')
    expect(VIGOR_METRICS.divergence.format(2)).toBe('+2 bullish moderate')
    expect(VIGOR_METRICS.divergence.format(-3)).toBe('-3 bearish strong')
    expect(VIGOR_METRICS.rsiBand.format(4.25)).toBe('oversold 4.3')
    expect(VIGOR_METRICS.rsiBand.format(-10)).toBe('overbought 10.0')
  })

  it('filters on the score, an unscored row having none', () => {
    const field = vigorField((v: Vigor | undefined) => v)
    expect(field.value(vigorOf(61))).toBe(61)
    expect(field.value(undefined)).toBeNull()
    expect(field.format(61.4)).toBe('61')
  })
})
