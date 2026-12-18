import { useEffect, useMemo } from 'react'
import { observer } from '@legendapp/state/react'
import { useVigorRankingStore } from '../../container/ContainerContext'
import { VigorRankingChart } from '../../components/charts/VigorRankingChart'

/**
 * TTRR: the instruments of a Portfolio's current Holdings ranked among
 * themselves by Vigor day by day, over the whole window (days before a
 * Holding was bought included). Reloads when the Holdings change.
 */
export const TtrrChart = observer(function TtrrChart({
  portfolioId,
  heldTickers,
}: {
  portfolioId: number
  /** The Holdings' tickers: a change means a different set to rank. */
  heldTickers: string[]
}) {
  const rankingStore = useVigorRankingStore()
  const scope = useMemo(() => ({ kind: 'ttrr' as const, portfolioId }), [portfolioId])
  const holdingsKey = [...heldTickers].sort().join(',')

  useEffect(() => {
    rankingStore.load(scope)
  }, [rankingStore, scope, holdingsKey])

  const { history, loading, error } = rankingStore.ranking(scope)
  return (
    <VigorRankingChart
      history={history}
      loading={loading}
      error={error}
      title="TTRR: Holdings ranked by Vigor"
      note="The instruments held today, including the days before they were bought."
      storageKey="ttrr"
      emptyText="No Vigor history yet for these Holdings."
    />
  )
})
