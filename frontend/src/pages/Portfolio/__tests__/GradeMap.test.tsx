import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, within } from '@testing-library/react'
import { GradeMap } from '../GradeMap'
import {
  fitDomain,
  layoutMap,
  MAP_AXIS_KEYS,
  mapAxis,
  MAX_RADIUS,
  MIN_RADIUS,
  placeLabels,
  radiusOf,
  type GradeMapRow,
} from '../gradeMapLayout'
import type { ConvictionValue } from '../../../domain/conviction/types'
import { gradeOf, resolveVigorThreshold } from '../../../domain/grade/grade'
import type { VigorThreshold } from '../../../domain/grade/types'
import type { Holding } from '../../../domain/portfolio/types'
import { buildTickerIndicators } from '../../../domain/radar/indicatorBuild'
import { vigorOf } from '../../../domain/vigor/testing/fixtures'

const fixed = (margin = 0): VigorThreshold => ({ base: 'fixed50', margin })
const LABELS = { returnLabel: 'Unrealized Gain', averageOf: 'Holdings’' }

interface Spec {
  gain?: number | null
  vigor?: number | null
  conviction?: ConvictionValue | null
  weight?: number | null
  xirr?: number | null
}

function row(ticker: string, spec: Spec = {}, margin = 0): GradeMapRow {
  const { gain = 0.1, vigor = 60, conviction = 1, weight = 0.1, xirr = 0.2 } = spec
  const holding = { ticker, name: null, weight, unrealizedGainPct: gain, xirr, weightedDaysOpen: 90 } as Holding
  return {
    holding,
    indicators: buildTickerIndicators(ticker, [], null),
    vigor: vigor === null ? undefined : vigorOf(vigor),
    conviction,
    grade: gradeOf({ return: gain, vigor, conviction }, resolveVigorThreshold(fixed(margin), [])),
  }
}

const VIGOR = mapAxis('vigor')
const GAIN = mapAxis('gain')
const at = (rows: GradeMapRow[], ticker: string, x = VIGOR, y = GAIN) =>
  layoutMap(rows, x, y, 0.1).points.find((p) => p.ticker === ticker)!

describe('Grade Map layout', () => {
  it('offers the nine measures, without LR50, Grade or Conviction', () => {
    expect(MAP_AXIS_KEYS).toEqual([
      'vigor', 'gain', 'xirr', 'daysOpen', 'momentum', 'cleanMomentum', 'bullish', 'trendRate', 'rsi',
    ])
  })

  it('places a higher Vigor further right and a higher gain further up', () => {
    const rows = [row('LOW', { vigor: 20, gain: -0.2 }), row('HIGH', { vigor: 80, gain: 0.3 })]
    expect(at(rows, 'HIGH').cx).toBeGreaterThan(at(rows, 'LOW').cx)
    expect(at(rows, 'HIGH').cy).toBeLessThan(at(rows, 'LOW').cy)
  })

  it('sizes by area, relative to the heaviest Holding, with a minimum', () => {
    expect(radiusOf(0.2, 0.2)).toBe(MAX_RADIUS)
    expect(radiusOf(0.05, 0.2)).toBeCloseTo(MAX_RADIUS / 2)
    expect(radiusOf(0.0001, 0.2)).toBe(MIN_RADIUS)
    expect(radiusOf(null, 0.2)).toBe(MIN_RADIUS)
  })

  it('draws the lightest last, on top', () => {
    const rows = [row('S', { weight: 0.01 }), row('L', { weight: 0.1 })]
    expect(layoutMap(rows, VIGOR, GAIN, 0.1).points.map((p) => p.ticker)).toEqual(['L', 'S'])
  })

  it('fits the bulk of the values, keeping 0 in range', () => {
    const [lo, hi] = fitDomain([0.1, 0.15, 0.2, 0.25, 0.3, 4], true)
    expect(lo).toBeLessThan(0)
    expect(hi).toBeGreaterThan(0.3)
    expect(hi).toBeLessThan(0.5)
  })

  it('leaves out no value that would not squash the others', () => {
    expect(fitDomain([0.1, 0.101, 0.102, 0.103, 0.2], true)[1]).toBeGreaterThan(0.2)
    expect(fitDomain([-0.2, 0.3], true)[1]).toBeGreaterThan(0.3)
  })

  it('finds outliers among a handful of Holdings, and more than one', () => {
    expect(fitDomain([0.1, 0.12, 0.15, 5], true)[1]).toBeLessThan(0.3)
    expect(fitDomain([0.1, 0.15, 0.2, 0.25, 4, 5], true)[1]).toBeLessThan(0.5)
  })

  it('copes with no values, or all of them 0', () => {
    expect(fitDomain([], true)).toEqual([-0.1, 0.1])
    expect(fitDomain([0, 0], false)).toEqual([0, 1])
  })

  it('pins an outlier inside the edge it lies beyond', () => {
    const rows = [0.1, 0.15, 0.2, 0.25, 0.3].map((gain, i) => row(`T${i}`, { gain }))
    rows.push(row('MOON', { gain: 4 }))
    const moon = at(rows, 'MOON')
    expect(moon.pinY).toBe('high')
    expect(moon.cy).toBeLessThan(at(rows, 'T4').cy)
    expect(at(rows, 'T4').pinY).toBeNull()
  })

  it('says where a Holding lacks a value, and never drops one', () => {
    const { points, missing } = layoutMap([row('A'), row('NEW', { xirr: null, vigor: null })], VIGOR, mapAxis('xirr'), 0.1)
    expect(points.map((p) => p.ticker)).toEqual(['A'])
    expect(missing[0].row.holding.ticker).toBe('NEW')
    expect(missing[0].axes.map((a) => a.key)).toEqual(['vigor', 'xirr'])
  })

  it('keeps the heaviest Holding’s label when labels collide', () => {
    const rows = Array.from({ length: 12 }, (_, i) => row(`T${i}`, { weight: i === 7 ? 0.1 : 0.01 }))
    const labels = placeLabels(layoutMap(rows, VIGOR, GAIN, 0.1).points, (p) => p.ticker)
    expect(labels[0].ticker).toBe('T7')
    expect(labels.length).toBeLessThan(rows.length)
  })
})

function renderMap(rows: GradeMapRow[], props: Partial<Parameters<typeof GradeMap>[0]> = {}, margin = 0) {
  const onSelect = vi.fn()
  const view = render(
    <GradeMap
      rows={rows}
      allRows={rows}
      threshold={resolveVigorThreshold(fixed(margin), [])}
      labels={LABELS}
      measureGap={() => 'no market data'}
      onSelect={onSelect}
      {...props}
    />,
  )
  return { ...view, onSelect }
}
const bubble = (ticker: string) => screen.getByRole('button', { name: new RegExp(`^${ticker},`) })
const across = () => screen.getByLabelText('Across') as HTMLSelectElement
const up = () => screen.getByLabelText('Up') as HTMLSelectElement

describe('GradeMap', () => {
  beforeEach(() => localStorage.clear())

  it('marks each Holding with its Grade and labels it with its Conviction', () => {
    renderMap([
      row('AAA', { conviction: 2 }),
      row('CCC', { gain: -0.2, vigor: 20, conviction: -1 }),
      row('NNN', { conviction: null, gain: 0.02, vigor: 90 }),
    ])
    expect(bubble('AAA')).toHaveAccessibleName(/Grade A/)
    expect(bubble('AAA').querySelector('path')?.getAttribute('class')).toContain('A')
    expect(bubble('CCC')).toHaveAccessibleName(/Grade C/)
    expect(bubble('NNN')).toHaveAccessibleName(/No Grade: missing Conviction/)
    expect(screen.getByText('AAA +2')).toBeTruthy()
    expect(screen.getByText('CCC −1')).toBeTruthy()
  })

  it('shows every figure on hover, LR50 included', () => {
    renderMap([row('AAA')])
    fireEvent.mouseEnter(bubble('AAA'))
    const tip = screen.getByRole('tooltip')
    for (const label of ['Weight', 'Unrealized Gain %', 'XIRR', 'Vigor', 'Conviction', 'Days open', 'LR50 %/d', 'RSI']) {
      expect(within(tip).getByText(label)).toBeTruthy()
    }
    expect(tip.textContent).toContain('10.00%')
    fireEvent.mouseLeave(bubble('AAA'))
    expect(screen.queryByRole('tooltip')).toBeNull()
  })

  it('hands over the Holding picked by click or keyboard', () => {
    const { onSelect } = renderMap([row('AAA')])
    fireEvent.click(bubble('AAA'))
    fireEvent.keyDown(bubble('AAA'), { key: 'Enter' })
    expect(onSelect.mock.calls).toEqual([['AAA'], ['AAA']])
  })

  it('saves the axes, swaps them when both would match, and resets', () => {
    const first = renderMap([row('AAA')])
    fireEvent.change(up(), { target: { value: 'xirr' } })
    first.unmount()
    renderMap([row('AAA')])
    expect(up().value).toBe('xirr')

    fireEvent.change(across(), { target: { value: 'xirr' } })
    expect([across().value, up().value]).toEqual(['xirr', 'vigor'])

    fireEvent.click(screen.getByRole('button', { name: 'Reset' }))
    expect([across().value, up().value]).toEqual(['vigor', 'gain'])
  })

  it('names the Grade corners only while the axes are the ones a Grade reads', () => {
    renderMap([row('AAA', { gain: 0.3 }), row('CCC', { gain: -0.3, vigor: 20, conviction: -1 })])
    expect(screen.getByText('A if Conviction > 0')).toBeTruthy()
    expect(screen.getByText('C if Conviction < 0')).toBeTruthy()
    fireEvent.change(up(), { target: { value: 'xirr' } })
    expect(screen.queryByText('A if Conviction > 0')).toBeNull()
  })

  it('leaves the C corner unnamed when no Holding is losing', () => {
    renderMap([row('AAA', { gain: 0.3 })])
    expect(screen.queryByText('C if Conviction < 0')).toBeNull()
  })

  it('draws the Vigor Threshold as a band when it has a margin', () => {
    const plain = renderMap([row('AAA')])
    expect(screen.queryByTestId('vigor-band')).toBeNull()
    plain.unmount()
    renderMap([row('AAA')], {}, 5)
    expect(Number(screen.getByTestId('vigor-band').getAttribute('width'))).toBeGreaterThan(0)
  })

  it('lists the Holdings off the scale and those not on the map', () => {
    const rows = [0.1, 0.15, 0.2, 0.25, 0.3].map((gain, i) => row(`T${i}`, { gain }))
    renderMap([...rows, row('MOON', { gain: 4 }), row('NEW', { vigor: null })])
    expect(screen.getByText(/Off the scale/).textContent).toContain('MOON ▲ 400.00%')
    expect(screen.getByText(/Not on the map/).textContent).toContain('NEW (no Vigor: not scored)')
  })

  it('lists what is missing while other measures load, with the row’s reason for a radar measure', () => {
    renderMap([row('AAA'), row('NEW', { xirr: null })], { loading: true })
    fireEvent.change(up(), { target: { value: 'xirr' } })
    expect(screen.getByText(/Not on the map/).textContent).toContain('NEW (no XIRR: under 30 days old')
    fireEvent.change(up(), { target: { value: 'rsi' } })
    expect(screen.getByText(/Not on the map/).textContent).toContain('AAA (no RSI: no market data)')
  })

  it('keeps an open tooltip up to date, and the focused one once the pointer leaves', () => {
    const view = renderMap([row('AAA'), row('BBB', { gain: 0.3 })])
    fireEvent.focus(bubble('AAA'))
    fireEvent.mouseEnter(bubble('BBB'))
    expect(screen.getByRole('tooltip').textContent).toContain('BBB')
    fireEvent.mouseLeave(bubble('BBB'))
    expect(screen.getByRole('tooltip').textContent).toContain('Grade A')
    const updated = [row('AAA', { conviction: -1 })]
    view.rerender(
      <GradeMap
        rows={updated}
        allRows={updated}
        threshold={resolveVigorThreshold(fixed(), [])}
        labels={LABELS}
        measureGap={() => ''}
        onSelect={() => {}}
      />,
    )
    expect(screen.getByRole('tooltip').textContent).toContain('Grade B')
  })

  it('counts the Holdings the filters leave', () => {
    const all = [row('AAA'), row('BBB')]
    const view = renderMap([all[0]], { allRows: all })
    expect(screen.getByText(/1 of 2 Holdings/)).toBeTruthy()
    view.unmount()
    renderMap([], { allRows: all })
    expect(screen.getByText('No Holdings match the filters.')).toBeTruthy()
  })
})
