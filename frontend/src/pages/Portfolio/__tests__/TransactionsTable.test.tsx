import { describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, within } from '@testing-library/react'
import { TransactionsTable } from '../TransactionsTable'
import { Decimal } from '../../../domain/shared/Decimal'
import type { Portfolio, PortfolioTransaction, TransactionKind } from '../../../domain/portfolio/types'
import { closedLot } from '../../../domain/portfolio/testing/fixtures'

const PORTFOLIO: Portfolio = {
  id: 1,
  name: 'US',
  currency: 'USD',
  createdAt: new Date('2024-01-01T00:00:00Z'),
  updatedAt: new Date('2024-01-01T00:00:00Z'),
}

function tx(id: number, kind: TransactionKind, date: string, ticker: string, units: number, price: number): PortfolioTransaction {
  return {
    id,
    kind,
    date: new Date(`${date}T00:00:00`),
    ticker,
    units: Decimal.from(units),
    price: Decimal.from(price),
    fees: Decimal.from(0),
    fxRate: null,
    amount: null,
    note: null,
    session: null,
  }
}

// Two SPY Buys, then a Sell of 15 consuming all of the first and half the second.
const TRANSACTIONS = [
  tx(1, 'buy', '2024-01-02', 'SPY', 10, 100),
  tx(2, 'buy', '2024-01-03', 'SPY', 10, 120),
  tx(3, 'sell', '2024-01-04', 'SPY', 15, 140),
]
const CLOSED = [
  closedLot(3, 'SPY', '2024-01-02', '2024-01-04', 10, 1010, 1395.33),
  closedLot(3, 'SPY', '2024-01-03', '2024-01-04', 5, 600, 697.67),
]

function renderTable(closedLots = CLOSED) {
  return render(
    <TransactionsTable
      portfolio={PORTFOLIO}
      transactions={TRANSACTIONS}
      closedLots={closedLots}
      heldTickers={['SPY']}
      onUpdate={vi.fn(async () => {})}
      onDelete={vi.fn()}
    />,
  )
}

const rowOf = (text: string) => screen.getByText(text).closest('tr') as HTMLElement

/** The text of `row`'s cell in the column headed `header` of its own table. */
function cellUnder(row: HTMLElement, header: string): string {
  const table = row.closest('table') as HTMLElement
  const headers = Array.from(table.querySelectorAll(':scope > thead th'))
  const index = headers.findIndex((th) => th.textContent?.startsWith(header))
  let column = 0
  for (const td of Array.from(row.querySelectorAll(':scope > td'))) {
    if (column === index) return td.textContent ?? ''
    column += (td as HTMLTableCellElement).colSpan
    if (column > index) return ''
  }
  return ''
}

const SELL_TOGGLE = 'Show the Lots consumed by the Sell of SPY on 2024-01-04'

describe('TransactionsTable Sell breakdown', () => {
  it("shows each Sell's Realized Gain, the sum of its Closed Lots, and nothing for Buys", () => {
    renderTable()

    const sell = screen.getByRole('button', { name: SELL_TOGGLE }).closest('tr') as HTMLElement
    // 385.33 + 97.67.
    expect(cellUnder(sell, 'Realized Gain')).toBe('$483')
    const buy = screen.getAllByText('Buy')[0].closest('tr') as HTMLElement
    expect(cellUnder(buy, 'Realized Gain')).toBe('')
    expect(screen.queryByRole('button', { name: /Show the Lots consumed by the Buy/ })).toBeNull()
  })

  it('expands a Sell into the Lots it consumed, and collapses again', () => {
    renderTable()
    expect(screen.queryByText('Lot 2024-01-02')).toBeNull()

    fireEvent.click(screen.getByRole('button', { name: SELL_TOGGLE }))

    const breakdown = screen.getByRole('table', { name: 'Lots consumed by the Sell of SPY on 2024-01-04' })
    const first = within(breakdown).getByText('Lot 2024-01-02').closest('tr') as HTMLElement
    expect(cellUnder(first, 'Units')).toBe('10')
    expect(cellUnder(first, 'Cost')).toBe('$1,010')
    expect(cellUnder(first, 'Proceeds')).toBe('$1,395')
    expect(cellUnder(first, 'Realized Gain')).toContain('$385')
    expect(cellUnder(first, 'Days held')).toBe('2')
    const second = within(breakdown).getByText('Lot 2024-01-03').closest('tr') as HTMLElement
    expect(cellUnder(second, 'Units')).toBe('5')
    expect(cellUnder(second, 'Cost')).toBe('$600')
    expect(cellUnder(second, 'Realized Gain')).toContain('$98')
    // The parts add up to the Sell's total.
    const total = within(breakdown).getByText('Total').closest('tr') as HTMLElement
    expect(cellUnder(total, 'Realized Gain')).toContain('$483')
    expect(cellUnder(total, 'Proceeds')).toBe('$2,093')

    fireEvent.click(
      screen.getByRole('button', { name: 'Hide the Lots consumed by the Sell of SPY on 2024-01-04' }),
    )
    expect(screen.queryByText('Lot 2024-01-02')).toBeNull()
  })

  it('places the breakdown right beneath its Sell, across the whole row', () => {
    renderTable()
    fireEvent.click(screen.getByRole('button', { name: SELL_TOGGLE }))

    const sell = screen.getByRole('button', { name: /Hide the Lots/ }).closest('tr') as HTMLElement
    const breakdownRow = screen
      .getByRole('table', { name: /Lots consumed/ })
      .closest('td')
      ?.closest('tr') as HTMLElement
    expect(sell.nextElementSibling).toBe(breakdownRow)
    const span = (row: HTMLElement) =>
      Array.from(row.querySelectorAll(':scope > td')).reduce(
        (n, td) => n + (td as HTMLTableCellElement).colSpan,
        0,
      )
    expect(span(breakdownRow)).toBe(span(sell))
  })

  it('offers no breakdown while the Closed Lots are not loaded', () => {
    renderTable([])

    expect(screen.queryByRole('button', { name: SELL_TOGGLE })).toBeNull()
    expect(cellUnder(rowOf('Sell'), 'Realized Gain')).toBe('—')
  })
})

describe('TransactionsTable Deposits and Withdrawals', () => {
  const deposit: PortfolioTransaction = {
    id: 9,
    kind: 'deposit',
    date: new Date('2024-01-01T00:00:00'),
    ticker: null,
    units: null,
    price: null,
    fees: Decimal.from(0),
    fxRate: null,
    amount: Decimal.from(1500),
    note: 'Opening',
    session: null,
  }

  it('shows a Deposit by its amount and note, styled apart from Buys, without a breakdown', () => {
    render(
      <TransactionsTable
        portfolio={PORTFOLIO}
        transactions={[deposit, ...TRANSACTIONS]}
        closedLots={CLOSED}
        heldTickers={['SPY']}
        onUpdate={vi.fn(async () => {})}
        onDelete={vi.fn()}
      />,
    )

    const row = rowOf('Opening')
    expect(cellUnder(row, 'Amount')).toBe('1,500')
    expect(cellUnder(row, 'Realized Gain')).toBe('')
    expect(within(row).queryByRole('button', { name: /Lots consumed/ })).toBeNull()
    const depositKind = within(row).getByText('Deposit')
    const buyKind = screen.getAllByText('Buy')[0]
    expect(depositKind.className).not.toBe(buyKind.className)
  })
})

describe('TransactionsTable flags prices outside their session (#134)', () => {
  // AMD's session for Saturday 2026-01-31 is Friday's.
  const FRIDAY = { date: new Date('2026-01-30T00:00:00'), close: 236.73, low: 234.55, high: 245.24 }
  const withSession = (t: PortfolioTransaction): PortfolioTransaction => ({ ...t, session: FRIDAY })

  function renderWith(transactions: PortfolioTransaction[]) {
    render(
      <TransactionsTable
        portfolio={PORTFOLIO}
        transactions={transactions}
        closedLots={[]}
        heldTickers={[]}
        onUpdate={vi.fn(async () => {})}
        onDelete={vi.fn()}
      />,
    )
  }

  it('flags a price outside its range, saying how far, and counts the flags', () => {
    renderWith([
      withSession(tx(1, 'buy', '2026-01-31', 'AMD', 4, 515)),
      withSession(tx(2, 'buy', '2026-01-31', 'AMD', 1, 240)),
    ])

    const flags = screen.getAllByRole('img')
    expect(flags).toHaveLength(1)
    expect(flags[0]).toHaveAccessibleName("Price is 110% above AMD's range on 2026-01-30 (234.55–245.24)")
    expect(flags[0].closest('tr')).toBe(screen.getAllByRole('row').find((r) => r.textContent?.includes('515')))
    expect(screen.getByRole('status')).toHaveTextContent("1 Transaction has a price outside its session's range")
  })

  it('shows no flags or count when every price is inside its range or has no session', () => {
    renderWith([withSession(tx(1, 'buy', '2026-01-31', 'AMD', 1, 240)), tx(2, 'buy', '2026-01-31', 'AMD', 1, 515)])

    expect(screen.queryByRole('img')).toBeNull()
    expect(screen.queryByRole('status')).toBeNull()
  })

  it('counts several flags in the plural', () => {
    renderWith([
      withSession(tx(1, 'buy', '2026-01-31', 'AMD', 4, 515)),
      withSession(tx(2, 'sell', '2026-01-31', 'AMD', 1, 100)),
    ])

    expect(screen.getByRole('status')).toHaveTextContent("2 Transactions have prices outside their session's range")
  })
})
