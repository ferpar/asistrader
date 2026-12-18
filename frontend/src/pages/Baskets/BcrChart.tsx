import { useEffect } from 'react'
import { observer } from '@legendapp/state/react'
import { useVigorRankingStore } from '../../container/ContainerContext'
import { VigorRankingChart } from '../../components/charts/VigorRankingChart'

const BCR = { kind: 'bcr' } as const

/**
 * BCR: the Baskets the user can see and the Benchmarks, ranked by Vigor day
 * by day.
 */
export const BcrChart = observer(function BcrChart({
  version = 0,
}: {
  /** Bumped when the Baskets change (created, renamed, deleted, new members), to reload. */
  version?: number
}) {
  const rankingStore = useVigorRankingStore()

  useEffect(() => {
    rankingStore.load(BCR)
  }, [rankingStore, version])

  const { history, loading, error } = rankingStore.ranking(BCR)
  return (
    <VigorRankingChart
      history={history}
      loading={loading}
      error={error}
      title="BCR: Baskets and Benchmarks ranked by Vigor"
      note="Each Basket on its Basket Index, each Benchmark on its closes."
      storageKey="bcr"
      emptyText="No Vigor history yet for any Basket or Benchmark."
    />
  )
})
