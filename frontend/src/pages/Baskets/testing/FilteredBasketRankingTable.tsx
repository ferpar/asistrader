import type { ComponentProps } from 'react'
import { BasketRankingTable, useBasketRankingFilters } from '../BasketRankingTable'

/**
 * The Basket ranking table holding its own filters, as the page wires it,
 * for tests of the table alone.
 */
export function FilteredBasketRankingTable({
  yearlyTarget = 0.3,
  ...props
}: Omit<ComponentProps<typeof BasketRankingTable>, 'filter'> & {
  /** The user's Yearly Target; 30% unless given. */
  yearlyTarget?: number
}) {
  const filter = useBasketRankingFilters(props.rows, yearlyTarget)
  return <BasketRankingTable {...props} filter={filter} />
}
