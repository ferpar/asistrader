import { describe, expect, it } from 'vitest'
import { render } from '@testing-library/react'
import { StartingPriceLabel } from '../StartingPrice'

const fmt = (value: number) => `$${value.toFixed(2)}`
// Local time: Wed 23 Dec 2026, 15:00.
const WED_1500 = new Date(2026, 11, 23, 15, 0)

describe('StartingPriceLabel', () => {
  it('shows a Quote with the time it was taken', () => {
    const { container } = render(
      <StartingPriceLabel
        price={{ kind: 'quote', price: 504.94, asOf: new Date(2026, 11, 23, 14, 50) }}
        fmt={fmt}
        now={WED_1500}
      />,
    )

    expect(container).toHaveTextContent('Quote: $504.94 as of 14:50')
  })

  it('shows the Last Close with its date when there is no Quote yet', () => {
    const { container } = render(
      <StartingPriceLabel price={{ kind: 'last_close', price: 11.25, date: '2026-12-22' }} fmt={fmt} />,
    )

    expect(container).toHaveTextContent(/^No Quote yet: \$11\.25 close 22 Dec/)
    expect(container.querySelector('[title]')?.getAttribute('title')).toMatch(/^No Quote yet: the Last Close/)
  })
})
