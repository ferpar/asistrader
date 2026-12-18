import { describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { Decimal } from '../../../domain/shared/Decimal'
import type { Portfolio, PortfolioTransaction } from '../../../domain/portfolio/types'
import { TransactionForm } from '../TransactionForm'

vi.mock('../../../container/ContainerContext', () => ({
  useTickerStore: () => ({ tickers$: { get: () => [] }, loadTickers: vi.fn() }),
}))

const portfolio: Portfolio = {
  id: 1,
  name: 'Broker',
  currency: 'EUR',
  createdAt: new Date(2024, 0, 1),
  updatedAt: new Date(2024, 0, 1),
}

function setDate(value: string) {
  fireEvent.change(screen.getByLabelText('Date'), { target: { value } })
}

describe('TransactionForm', () => {
  it('records a Deposit as an amount in Portfolio currency with a note', async () => {
    const onSubmit = vi.fn().mockResolvedValue(undefined)
    render(<TransactionForm portfolio={portfolio} heldTickers={[]} onSubmit={onSubmit} />)

    fireEvent.change(screen.getByLabelText('Kind'), { target: { value: 'deposit' } })
    expect(screen.queryByLabelText('Ticker')).toBeNull()
    setDate('2024-01-02')
    fireEvent.change(screen.getByLabelText('Amount (EUR)'), { target: { value: '1000' } })
    fireEvent.change(screen.getByLabelText('Note'), { target: { value: 'Salary' } })
    fireEvent.click(screen.getByRole('button', { name: 'Add Deposit' }))

    await waitFor(() =>
      expect(onSubmit).toHaveBeenCalledWith({
        kind: 'deposit',
        date: '2024-01-02',
        amount: 1000,
        note: 'Salary',
      }),
    )
  })

  it('asks for a positive amount', () => {
    const onSubmit = vi.fn()
    render(<TransactionForm portfolio={portfolio} heldTickers={[]} onSubmit={onSubmit} />)

    fireEvent.change(screen.getByLabelText('Kind'), { target: { value: 'withdrawal' } })
    fireEvent.click(screen.getByRole('button', { name: 'Add Withdrawal' }))

    expect(onSubmit).not.toHaveBeenCalled()
    expect(screen.getByText(/positive amount/i)).toBeTruthy()
  })

  it('edits a Withdrawal starting from its amount and note', async () => {
    const withdrawal: PortfolioTransaction = {
      id: 7,
      kind: 'withdrawal',
      date: new Date(2024, 0, 3),
      ticker: null,
      units: null,
      price: null,
      fees: Decimal.from(0),
      fxRate: null,
      amount: Decimal.from(250),
      note: 'Rent',
    }
    const onSubmit = vi.fn().mockResolvedValue(undefined)
    render(
      <TransactionForm portfolio={portfolio} heldTickers={[]} initial={withdrawal} onSubmit={onSubmit} />,
    )

    expect((screen.getByLabelText('Amount (EUR)') as HTMLInputElement).value).toBe('250')
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() =>
      expect(onSubmit).toHaveBeenCalledWith({
        kind: 'withdrawal',
        date: '2024-01-03',
        amount: 250,
        note: 'Rent',
      }),
    )
  })

  it('still records a Buy with its instrument fields', async () => {
    const onSubmit = vi.fn().mockResolvedValue(undefined)
    render(<TransactionForm portfolio={portfolio} heldTickers={[]} onSubmit={onSubmit} />)

    setDate('2024-01-02')
    fireEvent.change(screen.getByLabelText('Ticker'), { target: { value: 'spy' } })
    fireEvent.change(screen.getByLabelText('Units'), { target: { value: '2' } })
    fireEvent.change(screen.getByLabelText('Price'), { target: { value: '400' } })
    fireEvent.click(screen.getByRole('button', { name: 'Add Buy' }))

    await waitFor(() =>
      expect(onSubmit).toHaveBeenCalledWith({
        kind: 'buy',
        date: '2024-01-02',
        ticker: 'SPY',
        units: 2,
        price: 400,
        fees: 0,
        fxRate: undefined,
      }),
    )
  })
})
