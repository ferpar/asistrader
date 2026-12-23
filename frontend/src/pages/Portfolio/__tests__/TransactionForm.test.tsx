import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { Decimal } from '../../../domain/shared/Decimal'
import type { Portfolio, PortfolioTransaction } from '../../../domain/portfolio/types'
import { TransactionForm } from '../TransactionForm'
import { localTodayIso } from '../../../utils/dateOnly'

// Stores are stable across renders, as the container's are.
const market = vi.hoisted(() => {
  const state = {
    tickers: [] as { symbol: string; currency: string; priceHint: number }[],
    fetchSession: vi.fn(),
    fetchStartingPrice: vi.fn(),
  }
  return {
    state,
    tickerStore: {
      tickers$: { get: () => state.tickers },
      loadTickers: vi.fn(),
      fetchStartingPrice: (symbol: string) => state.fetchStartingPrice(symbol),
    },
    portfolioStore: {
      fetchSession: (id: number, ticker: string, on: string) => state.fetchSession(id, ticker, on),
    },
  }
})

vi.mock('../../../container/ContainerContext', () => ({
  useTickerStore: () => market.tickerStore,
  usePortfolioStore: () => market.portfolioStore,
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
      session: null,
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

describe('TransactionForm checks a Buy or Sell against the market (#134)', () => {
  // AMD's session for Saturday 2026-01-31 is Friday's, in an EUR Portfolio.
  const FRIDAY = { date: new Date(2026, 0, 30), close: 236.73, low: 234.55, high: 245.24 }

  beforeEach(() => {
    market.state.tickers = [{ symbol: 'AMD', currency: 'USD', priceHint: 2 }]
    market.state.fetchSession.mockReset().mockResolvedValue({ session: FRIDAY, fxRate: 0.85 })
    market.state.fetchStartingPrice
      .mockReset()
      .mockResolvedValue({ kind: 'quote', price: 504.94, asOf: new Date(Date.now() - 10 * 60_000) })
  })

  function enterBuy(date: string, price?: string) {
    const onSubmit = vi.fn().mockResolvedValue(undefined)
    render(<TransactionForm portfolio={portfolio} heldTickers={[]} onSubmit={onSubmit} />)
    setDate(date)
    fireEvent.change(screen.getByLabelText('Ticker'), { target: { value: 'amd' } })
    if (price !== undefined) fireEvent.change(screen.getByLabelText('Price'), { target: { value: price } })
    return onSubmit
  }

  const priceInput = () => screen.getByLabelText('Price') as HTMLInputElement
  const unitsInput = () => screen.getByLabelText('Units') as HTMLInputElement

  it("suggests the close of a past date's session, filling Price only when clicked", async () => {
    enterBuy('2026-01-31')

    const chip = await screen.findByRole('button', { name: 'Close 2026-01-30: $236.73' })
    expect(market.state.fetchSession).toHaveBeenCalledWith(1, 'AMD', '2026-01-31')
    expect(priceInput().value).toBe('')

    fireEvent.click(chip)
    expect(priceInput().value).toBe('236.73')
  })

  it("suggests today's Quote for today, with the time it was taken", async () => {
    enterBuy(localTodayIso())

    fireEvent.click(await screen.findByRole('button', { name: /^Quote: \$504\.94 as of \S/ }))
    expect(market.state.fetchStartingPrice).toHaveBeenCalledWith('AMD')
    expect(priceInput().value).toBe('504.94')
  })

  it('suggests the Last Close, with its date, for a ticker with no Quote yet (#142)', async () => {
    market.state.fetchStartingPrice.mockResolvedValue({ kind: 'last_close', price: 236.73, date: '2026-01-30' })
    enterBuy(localTodayIso())

    fireEvent.click(await screen.findByRole('button', { name: /^No Quote yet: \$236\.73 close 30 Jan/ }))
    expect(priceInput().value).toBe('236.73')
  })

  it('asks for no Quote on a past date', async () => {
    enterBuy('2026-01-31')

    await screen.findByRole('button', { name: /Close 2026-01-30/ })
    expect(market.state.fetchStartingPrice).not.toHaveBeenCalled()
  })

  it("warns when the price is outside the session's range, still saving", async () => {
    const onSubmit = enterBuy('2026-01-31', '515')
    fireEvent.change(unitsInput(), { target: { value: '4' } })

    expect(await screen.findByRole('status')).toHaveTextContent(
      "Price 515 is 110% above AMD's range on 2026-01-30 ($234.55–$245.24). 2026-01-31 had no session.",
    )
    fireEvent.click(screen.getByRole('button', { name: 'Add Buy' }))
    await waitFor(() => expect(onSubmit).toHaveBeenCalled())
  })

  it('does not warn inside the range', async () => {
    enterBuy('2026-01-31', '240')

    await screen.findByRole('button', { name: /Close 2026-01-30/ })
    expect(screen.queryByRole('status')).toBeNull()
  })

  it('suggests the whole units an amount buys after fees, at the stored FX rate', async () => {
    enterBuy('2026-01-31', '236.73')
    fireEvent.change(screen.getByLabelText('Fees'), { target: { value: '5' } })
    fireEvent.change(screen.getByLabelText('Amount to invest (EUR)'), { target: { value: '1000' } })

    // (1000 EUR - 5 USD × 0.85) / (236.73 USD × 0.85) = 4.95: 4 units, about €809 with the fees.
    const chip = await screen.findByRole('button', { name: /Suggested: 4 units \(≈ €809 invested\)/ })
    expect(unitsInput().value).toBe('')

    fireEvent.click(chip)
    expect(unitsInput().value).toBe('4')
  })

  it('sizes at the entered FX rate over the stored one', async () => {
    enterBuy('2026-01-31', '100')
    fireEvent.change(screen.getByLabelText(/FX rate/), { target: { value: '0.5' } })
    fireEvent.change(screen.getByLabelText('Amount to invest (EUR)'), { target: { value: '1000' } })

    expect(await screen.findByRole('button', { name: /Suggested: 20 units/ })).toBeTruthy()
  })

  it('offers no amount to invest on a Sell', () => {
    render(<TransactionForm portfolio={portfolio} heldTickers={['AMD']} onSubmit={vi.fn()} />)
    fireEvent.change(screen.getByLabelText('Kind'), { target: { value: 'sell' } })

    expect(screen.queryByLabelText('Amount to invest (EUR)')).toBeNull()
  })

  it('asks nothing of the market for a ticker AsisTrader does not have', () => {
    market.state.tickers = []
    enterBuy('2026-01-31', '515')

    expect(market.state.fetchSession).not.toHaveBeenCalled()
    expect(screen.queryByRole('status')).toBeNull()
  })
})
