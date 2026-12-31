import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import { staleCloses } from '../../domain/shared/staleClose'
import { parseDateOnly } from '../../utils/dateOnly'
import { StaleClosesNotice } from '../StaleClosesNotice'

const now = new Date('2026-12-30T12:00:00Z')
const notice = (...dates: string[]) =>
  render(<StaleClosesNotice closes={staleCloses(
    dates.map((date, i) => ({ symbol: `T${i}`, date: parseDateOnly(date) })),
    now,
  )} subject="Holdings" now={now} />)

describe('StaleClosesNotice', () => {
  it('says how many are out of date, and since when', () => {
    notice('2026-12-23', '2026-12-24', '2026-12-29')
    expect(screen.getByRole('status')).toHaveTextContent(/2 of 3 Holdings have no close newer than 24 Dec/)
  })

  it('says so when it is all of them', () => {
    notice('2026-12-23', '2026-12-24')
    expect(screen.getByRole('status')).toHaveTextContent(/All 2 Holdings/)
  })

  it('names the stale ones when they are a few, without blaming the update', () => {
    notice('2026-12-29', '2026-12-24', '2026-12-29', '2026-12-23', '2026-12-29')
    const text = screen.getByRole('status')
    expect(text).toHaveTextContent('2 of 5 Holdings have an out-of-date price: T1 (last price 24 Dec), T3 (last price 23 Dec).')
    expect(text).not.toHaveTextContent(/nightly/)
  })

  it('reads right for a single one', () => {
    notice('2026-12-24')
    expect(screen.getByRole('status')).toHaveTextContent(/1 of 1 Holdings has no close newer than 24 Dec/)
  })

  it('shows nothing while closes are fresh', () => {
    notice('2026-12-29')
    expect(screen.queryByRole('status')).toBeNull()
  })
})
