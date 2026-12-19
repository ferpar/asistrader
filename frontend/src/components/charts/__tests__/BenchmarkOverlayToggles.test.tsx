import { describe, it, expect, beforeEach } from 'vitest'
import { render, screen, fireEvent, within } from '@testing-library/react'
import type { Benchmark } from '../../../domain/benchmark/types'
import type { Basket } from '../../../domain/basket/types'
import { BenchmarkOverlayToggles } from '../BenchmarkOverlayToggles'
import { overlaySeries } from '../overlaySeries'
import { PICK_ORDER_STORAGE_KEY, useOverlaySelection } from '../useOverlaySelection'

const benchmarks: Benchmark[] = ['A', 'B', 'C', 'D', 'E'].map((s) => ({
  symbol: s,
  name: `Index ${s}`,
  currency: 'USD',
  listingCountry: 'US',
  tradingViewCode: null,
  isin: null,
  description: null,
}))
const baskets: Basket[] = [1, 2, 3, 4].map((id) => ({
  id,
  kind: 'personal',
  name: `Basket ${id}`,
  description: null,
  slug: null,
  style: null,
  members: [],
  memberMarkets: {},
}))

/** The chips and the chart's series (as its legend shows them), wired as the pages wire them. */
function Harness({ withBaskets = true }: { withBaskets?: boolean }) {
  const { selection, toggle, setByPickOrder } = useOverlaySelection()
  const series = overlaySeries(
    { key: 'p', label: 'Portfolio', color: 'var(--series-1)', points: [] },
    { benchmarks, benchmarkSeries: {}, baskets: withBaskets ? baskets : undefined, basketSeries: {}, selection },
  )
  return (
    <>
      <BenchmarkOverlayToggles
        benchmarks={benchmarks}
        baskets={withBaskets ? baskets : undefined}
        selection={selection}
        onToggle={toggle}
        onByPickOrderChange={setByPickOrder}
      />
      <ul aria-label="legend">
        {series.map((s) => (
          <li key={s.key} data-color={s.color}>
            {s.label}
          </li>
        ))}
      </ul>
    </>
  )
}

const chip = (name: string) => screen.getByRole('button', { name })
const swatchColor = (name: string) => (chip(name).querySelector('span') as HTMLElement).style.background
const legendColor = (name: string) =>
  within(screen.getByRole('list', { name: 'legend' })).getByText(name).getAttribute('data-color')
const pickOrderToggle = () => screen.getByRole('checkbox', { name: 'Colour by pick order' }) as HTMLInputElement

describe('BenchmarkOverlayToggles', () => {
  beforeEach(() => localStorage.clear())

  it('shows Indices and Baskets in separate labelled panels, Basket chips dashed', () => {
    render(<Harness />)
    expect(screen.getByRole('group', { name: 'Indices' }).className).toMatch(/panelIndices/)
    expect(screen.getByRole('group', { name: 'Baskets' }).className).toMatch(/panelBaskets/)
    expect(within(screen.getByRole('group', { name: 'Indices' })).getAllByRole('button')).toHaveLength(5)
    expect(within(screen.getByRole('group', { name: 'Baskets' })).getAllByRole('button')).toHaveLength(4)
    expect(chip('Basket 1').className).toMatch(/chipDashed/)
    expect(chip('Index A').className).not.toMatch(/chipDashed/)
  })

  it('labels the only panel "Indices" when there are no Baskets', () => {
    render(<Harness withBaskets={false} />)
    expect(screen.getByRole('group', { name: 'Indices' })).toBeTruthy()
    expect(screen.queryByRole('group', { name: 'Baskets' })).toBeNull()
  })

  it('colours by pick order by default, chips and legend alike', () => {
    render(<Harness />)
    expect(pickOrderToggle().checked).toBe(true)
    fireEvent.click(chip('Basket 3'))
    fireEvent.click(chip('Index D'))
    expect(legendColor('Basket 3')).toBe('var(--series-2)')
    expect(legendColor('Index D')).toBe('var(--series-3)')
    expect(swatchColor('Index D')).toBe('var(--series-3)')
    // Unpicking frees the colour for the next pick.
    fireEvent.click(chip('Basket 3'))
    fireEvent.click(chip('Index A'))
    expect(legendColor('Index A')).toBe('var(--series-2)')
    expect(swatchColor('Index A')).toBe('var(--series-2)')
  })

  it('caps pick-order mode at 7 overlays, disabling the other chips with a reason', () => {
    render(<Harness />)
    for (const name of ['Index A', 'Index B', 'Index C', 'Index D', 'Basket 1', 'Basket 2', 'Basket 3']) {
      fireEvent.click(chip(name))
    }
    expect((chip('Index E') as HTMLButtonElement).disabled).toBe(true)
    expect((chip('Basket 4') as HTMLButtonElement).disabled).toBe(true)
    expect(chip('Index E').getAttribute('title')).toMatch(/Up to 7 overlays/)
    expect((chip('Index A') as HTMLButtonElement).disabled).toBe(false)
    fireEvent.click(chip('Index A'))
    expect((chip('Index E') as HTMLButtonElement).disabled).toBe(false)
  })

  it('uses fixed colours by place in list, and no cap, when pick order is off', () => {
    render(<Harness />)
    fireEvent.click(pickOrderToggle())
    for (const name of ['Index E', 'Index A', 'Basket 2', 'Basket 1', 'Basket 3', 'Basket 4', 'Index B', 'Index C']) {
      fireEvent.click(chip(name))
    }
    expect((chip('Index D') as HTMLButtonElement).disabled).toBe(false)
    expect(legendColor('Index E')).toBe('var(--series-6)')
    expect(legendColor('Index A')).toBe('var(--series-2)')
    expect(legendColor('Basket 2')).toBe('var(--series-3)')
    expect(swatchColor('Basket 2')).toContain('var(--series-3)')
  })

  it('remembers the toggle across reloads', () => {
    const { unmount } = render(<Harness />)
    fireEvent.click(pickOrderToggle())
    expect(localStorage.getItem(PICK_ORDER_STORAGE_KEY)).toBe('0')
    unmount()
    render(<Harness />)
    expect(pickOrderToggle().checked).toBe(false)
  })
})
