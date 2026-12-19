import { countryName, flagOf } from '../../domain/basket/market'
import type { Ticker } from '../../domain/ticker/types'
import { exchangeValue, marketValue } from './listingColumns'

interface ListingCellProps {
  /** The instrument's facts; undefined while not loaded. */
  ticker: Ticker | undefined
  className?: string
  /** Class of the "—" shown when the value isn't known. */
  emptyClassName?: string
}

/** The Exchange cell: the venue's code, "—" without a TradingView Code. */
export function ExchangeCell({ ticker, className, emptyClassName }: ListingCellProps) {
  const exchange = exchangeValue(ticker)
  return (
    <td className={className}>
      {exchange ?? (
        <span className={emptyClassName} title="No TradingView Code">
          —
        </span>
      )}
    </td>
  )
}

/** The Market cell: flag and code, the country's name on hover; "—" when not known. */
export function MarketCell({ ticker, className, emptyClassName }: ListingCellProps) {
  const market = marketValue(ticker)
  return (
    <td className={className}>
      {market === null ? (
        <span className={emptyClassName} title="Unknown Market">
          —
        </span>
      ) : (
        <span title={countryName(market)}>
          {flagOf(market)} {market}
        </span>
      )}
    </td>
  )
}
