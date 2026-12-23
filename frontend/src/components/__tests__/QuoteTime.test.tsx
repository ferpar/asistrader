import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import { QuoteAsOf, QuoteValue } from '../QuoteTime'

// Local times. Wed 23 Dec 2026, 15:00; Monday 21 Dec, 09:00.
const WED_1500 = new Date(2026, 11, 23, 15, 0)
const MON_0900 = new Date(2026, 11, 21, 9, 0)

describe('QuoteAsOf', () => {
  it('says when a fresh Quote was taken', () => {
    render(<QuoteAsOf asOf={new Date(2026, 11, 23, 14, 50)} now={WED_1500} />)

    const label = screen.getByText('as of 14:50')
    expect(label.dataset.stale).toBeUndefined()
    expect(label.title).toBe('Quote taken Wed 23 Dec 2026, 14:50')
  })

  it('dims a stale Quote, with the day it was taken and a tooltip saying so', () => {
    render(<QuoteAsOf asOf={new Date(2026, 11, 18, 23, 50)} now={MON_0900} />)

    const label = screen.getByText('as of Fri 23:50')
    expect(label.dataset.stale).toBe('true')
    expect(label.title).toMatch(/^Stale Quote: taken Fri 18 Dec 2026, 23:50/)
  })

  it('shows nothing when the time is unknown', () => {
    const { container } = render(<QuoteAsOf asOf={null} />)

    expect(container).toBeEmptyDOMElement()
  })
})

describe('QuoteValue', () => {
  it('titles a figure with its Quote’s time', () => {
    render(<QuoteValue asOf={new Date(2026, 11, 23, 14, 50)} now={WED_1500}>$110.00</QuoteValue>)

    const figure = screen.getByText('$110.00')
    expect(figure.title).toBe('Quote taken Wed 23 Dec 2026, 14:50')
    expect(figure.dataset.stale).toBeUndefined()
  })

  it('dims a figure measured at a stale Quote', () => {
    render(<QuoteValue asOf={new Date(2026, 11, 18, 23, 50)} now={MON_0900}>$110.00</QuoteValue>)

    const figure = screen.getByText('$110.00')
    expect(figure.dataset.stale).toBe('true')
    expect(figure.title).toMatch(/^Stale Quote: taken Fri 18 Dec 2026, 23:50/)
  })

  it('never dims on a weekend', () => {
    const saturday = new Date(2026, 11, 19, 12, 0)
    render(<QuoteValue asOf={new Date(2026, 11, 18, 23, 50)} now={saturday}>$110.00</QuoteValue>)

    expect(screen.getByText('$110.00').dataset.stale).toBeUndefined()
  })

  it('can dim without a title, leaving the tooltip to the figure itself', () => {
    render(
      <QuoteValue asOf={new Date(2026, 11, 18, 23, 50)} now={MON_0900} titled={false}>
        chip
      </QuoteValue>,
    )

    const figure = screen.getByText('chip')
    expect(figure.dataset.stale).toBe('true')
    expect(figure.title).toBe('')
  })

  it('renders the figure as is when its Quote’s time is unknown', () => {
    const { container } = render(<QuoteValue asOf={null}>$110.00</QuoteValue>)

    expect(container.innerHTML).toBe('$110.00')
  })
})
