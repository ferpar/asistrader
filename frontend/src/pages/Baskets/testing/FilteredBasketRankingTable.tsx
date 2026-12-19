import type { ComponentProps } from 'react'
import { BasketRankingTable, useBasketRankingFilters } from '../BasketRankingTable'

/**
 * The Basket ranking table holding its own filters, as the page wires it,
 * for tests of the table alone.
 */
export function FilteredBasketRankingTable(props: Omit<ComponentProps<typeof BasketRankingTable>, 'filter'>) {
  const filter = useBasketRankingFilters(props.rows)
  return <BasketRankingTable {...props} filter={filter} />
}
