import { beforeEach, describe, expect, it } from 'vitest'
import { fireEvent, render, screen, within } from '@testing-library/react'
import { ClosedLotsTable } from '../ClosedLotsTable'
import { closedLot } from '../../../domain/portfolio/testing/fixtures'

// SPY's first Lot was partly consumed by two Sells (7 and 11): two Closed
// Lots. QQQ was fully sold. Realized Gain: 385.33 + 97.67 + 50 + (−10) = 523.
const CLOSED = [
  closedLot(7, 'SPY', '2024-01-02', '2024-01-04', 10, 1010, 1395.33),
  closedLot(7, 'SPY', '2024-01-03', '2024-01-04', 5, 600, 697.67),
  closedLot(9, 'QQQ', '2024-01-02', '2024-01-05', 1, 400, 390),
  closedLot(11, 'SPY', '2024-01-03', '2024-01-08', 5, 600, 650),
]

const renderTable = () => render(<ClosedLotsTable closedLots={CLOSED} currency="USD" />)

/** The text of `row`'s cell in the column headed `header`. */
function cellUnder(row: HTMLElement, header: string): string {
  const headers = Array.from(document.querySelectorAll('thead th'))
  const index = headers.findIndex((th) => th.textContent?.startsWith(header))
  let column = 0
  for (const td of Array.from(row.querySelectorAll('td'))) {
    if (column === index) return td.textContent ?? ''
    column += td.colSpan
    if (column > index) return ''
  }
  return ''
}

const columns = (row: HTMLElement) =>
  Array.from(row.querySelectorAll('td')).reduce((n, td) => n + td.colSpan, 0)
const rowOf = (text: string | RegExp) => screen.getByText(text).closest('tr') as HTMLElement
/** Closed Lot rows top to bottom, as "TICKER bought→sold". */
const order = () =>
  Array.from(document.querySelectorAll('tbody tr[data-closed-lot]')).map((tr) =>
    tr.getAttribute('data-closed-lot'),
  )
const header = (label: string) =>
  Array.from(document.querySelectorAll('thead th')).find((th) =>
    th.textContent?.startsWith(label),
  ) as HTMLElement
const groupToggle = () => screen.getByLabelText('Group by instrument') as HTMLInputElement

describe('ClosedLotsTable', () => {
  beforeEach(() => localStorage.clear())

  it('lists every Closed Lot, grouped by instrument with per-instrument totals', () => {
    renderTable()

    expect(order()).toEqual([
      'QQQ 2024-01-02→2024-01-05',
      'SPY 2024-01-02→2024-01-04',
      'SPY 2024-01-03→2024-01-04',
      'SPY 2024-01-03→2024-01-08',
    ])
    const spy = rowOf('· 3 Closed Lots')
    expect(spy.textContent).toContain('SPY')
    expect(cellUnder(spy, 'Units')).toBe('20')
    expect(cellUnder(spy, 'Cost')).toBe('$2,210')
    expect(cellUnder(spy, 'Proceeds')).toBe('$2,743')
    expect(cellUnder(spy, 'Realized Gain')).toBe('$533')
    expect(columns(spy)).toBe(columns(rowOf('2024-01-02 → 2024-01-05')))
    const qqq = rowOf('· 1 Closed Lot')
    expect(cellUnder(qqq, 'Realized Gain')).toBe('-$10')
  })

  it('shows a Closed Lot with its dates, money, relative gain and days held', () => {
    renderTable()

    const row = rowOf('2024-01-03 → 2024-01-08')
    expect(cellUnder(row, 'Units')).toBe('5')
    expect(cellUnder(row, 'Buy price')).toBe('120 USD')
    expect(cellUnder(row, 'Sell price')).toBe('130 USD')
    expect(cellUnder(row, 'Cost')).toBe('$600')
    expect(cellUnder(row, 'Proceeds')).toBe('$650')
    expect(cellUnder(row, 'Realized Gain')).toBe('$50')
    expect(cellUnder(row, 'Realized Gain %')).toBe('8.33%')
    expect(cellUnder(row, 'Days held')).toBe('5')
  })

  it('totals every Closed Lot: the Realized Gain', () => {
    renderTable()

    const total = rowOf(/^All Closed Lots/)
    expect(total.closest('tfoot')).toBeTruthy()
    expect(cellUnder(total, 'Cost')).toBe('$2,610')
    expect(cellUnder(total, 'Proceeds')).toBe('$3,133')
    expect(cellUnder(total, 'Realized Gain')).toBe('$523')
  })

  it('ungrouped: one list, sorted as a whole, and the choice is saved', () => {
    const first = renderTable()
    fireEvent.click(groupToggle())

    expect(screen.queryByText(/· \d+ Closed Lots?/)).toBeNull()
    // Replay order: Sell by Sell.
    expect(order()).toEqual([
      'SPY 2024-01-02→2024-01-04',
      'SPY 2024-01-03→2024-01-04',
      'QQQ 2024-01-02→2024-01-05',
      'SPY 2024-01-03→2024-01-08',
    ])

    fireEvent.click(header('Realized Gain'))
    expect(order()).toEqual([
      'QQQ 2024-01-02→2024-01-05',
      'SPY 2024-01-03→2024-01-08',
      'SPY 2024-01-03→2024-01-04',
      'SPY 2024-01-02→2024-01-04',
    ])

    first.unmount()
    renderTable()
    expect(groupToggle().checked).toBe(false)
  })

  it('grouped: sorts within each instrument', () => {
    renderTable()

    fireEvent.click(header('Realized Gain'))
    fireEvent.click(header('Realized Gain'))
    expect(order()).toEqual([
      'QQQ 2024-01-02→2024-01-05',
      'SPY 2024-01-02→2024-01-04',
      'SPY 2024-01-03→2024-01-04',
      'SPY 2024-01-03→2024-01-08',
    ])
  })

  it('filters by ticker, keeping whole-instrument totals and the grand total', () => {
    renderTable()

    fireEvent.change(within(screen.getByRole('group', { name: 'Filters' })).getByRole('searchbox'), {
      target: { value: 'QQQ' },
    })

    expect(order()).toEqual(['QQQ 2024-01-02→2024-01-05'])
    expect(screen.queryByText(/SPY/)).toBeNull()
    expect(cellUnder(rowOf(/^All Closed Lots/), 'Realized Gain')).toBe('$523')
  })

  it('offers the docking toggles in its toolbar', () => {
    renderTable()

    const toolbar = screen.getByRole('group', { name: 'Closed Lots table options' })
    expect(within(toolbar).getByLabelText('Dock header')).toBeTruthy()
    expect(within(toolbar).getByLabelText('Dock columns')).toBeTruthy()
  })
})
