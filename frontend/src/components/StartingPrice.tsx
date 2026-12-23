import type { StartingPrice } from '../domain/ticker/startingPrice'
import { QuoteAsOf } from './QuoteTime'
import { LastCloseValue } from './radar/LastClose'

/** Why a form shows a Last Close instead of a Quote. */
export const NO_QUOTE_YET_TITLE =
  'No Quote yet: the Last Close, the close of the latest finished session. ' +
  'Its first Quote is on its way and replaces it on the next lookup.'

/**
 * The price a form starts from, saying what it is (#142): "Quote: $504.94
 * as of 15:00", or, with no Quote yet, "No Quote yet: $504.94 close 22 Dec".
 * The time and date read as they do on the Trades table and Radar.
 */
export function StartingPriceLabel({
  price,
  fmt,
  now = new Date(),
}: {
  price: StartingPrice
  fmt: (value: number) => string
  now?: Date
}) {
  if (price.kind === 'quote') {
    return (
      <>
        Quote: {fmt(price.price)} <QuoteAsOf asOf={price.asOf} now={now} />
      </>
    )
  }
  return (
    <>
      No Quote yet:{' '}
      <LastCloseValue close={price.price} date={price.date} fmt={fmt} title={NO_QUOTE_YET_TITLE} />
    </>
  )
}
