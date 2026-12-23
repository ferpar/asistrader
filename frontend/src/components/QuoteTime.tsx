import type { ReactNode } from 'react'
import { describeQuoteTime, formatQuoteTime, isQuoteStale } from '../domain/shared/quoteTime'
import styles from './QuoteTime.module.css'

/**
 * How figures built on a Quote show when it was taken (ADR 0010), the same
 * in every view: `QuoteAsOf` labels a figure or column "as of 15:00", and
 * `QuoteValue` wraps a figure so its tooltip says when its Quote was taken.
 * Both dim when the Quote is stale (`isQuoteStale`). Neither asks for a
 * Quote: they only read the time of one already fetched.
 */

/** "as of 15:00" ("as of Fri 23:50" on another day); nothing when the time is unknown. */
export function QuoteAsOf({ asOf, now = new Date() }: { asOf: Date | null; now?: Date }) {
  if (!asOf) return null
  const stale = isQuoteStale(asOf, now)
  return (
    <span
      className={`${styles.asOf} ${stale ? styles.stale : ''}`}
      title={describeQuoteTime(asOf, now)}
      data-stale={stale || undefined}
    >
      as of {formatQuoteTime(asOf, now)}
    </span>
  )
}

/** A figure measured at a Quote: titled with when the Quote was taken, dimmed
 *  when it's stale. Rendered as is when the time is unknown. `titled={false}`
 *  only dims, for a figure that shows its own tooltip or popover. */
export function QuoteValue({
  asOf,
  now = new Date(),
  titled = true,
  children,
}: {
  asOf: Date | null
  now?: Date
  titled?: boolean
  children: ReactNode
}) {
  if (!asOf) return <>{children}</>
  const stale = isQuoteStale(asOf, now)
  return (
    <span
      className={stale ? styles.stale : undefined}
      title={titled ? describeQuoteTime(asOf, now) : undefined}
      data-stale={stale || undefined}
    >
      {children}
    </span>
  )
}
