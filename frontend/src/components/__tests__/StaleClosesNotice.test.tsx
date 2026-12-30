import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import { staleCloses } from '../../domain/shared/staleClose'
import { parseDateOnly } from '../../utils/dateOnly'
import { StaleClosesNotice } from '../StaleClosesNotice'

const now = new Date('2026-12-30T12:00:00Z')
const notice = (...dates: string[]) =>
  render(<StaleClosesNotice closes={staleCloses(dates.map(parseDateOnly), now)} subject="Holdings" now={now} />)

describe('StaleClosesNotice', () => {
  it('says how many are out of date, and since when', () => {
    notice('2026-12-23', '2026-12-24', '2026-12-29')
    expect(screen.getByRole('status')).toHaveTextContent(/2 of 3 Holdings have no close newer than 24 Dec/)
  })

  it('says so when it is all of them', () => {
    notice('2026-12-23', '2026-12-24')
    expect(screen.getByRole('status')).toHaveTextContent(/All 2 Holdings/)
  })

  it('shows nothing while closes are fresh', () => {
    notice('2026-12-29')
    expect(screen.queryByRole('status')).toBeNull()
  })
})
