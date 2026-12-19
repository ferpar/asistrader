import { useEffect, useMemo } from 'react'
import { observer } from '@legendapp/state/react'
import { useVigorRankingStore } from '../../container/ContainerContext'
import { VigorRankingChart } from '../../components/charts/VigorRankingChart'
import { seriesId } from '../../domain/vigor/ranking'
import type { RankingRow } from '../../domain/basket/types'

const BCR = { kind: 'bcr' } as const

/** The BCR series of a Basket ranking row: a Basket by its id, a Benchmark by its symbol. */
export const bcrSeriesId = (row: RankingRow): string =>
  seriesId({ kind: row.kind === 'benchmark' ? 'benchmark' : 'basket', key: String(row.id) })

/**
 * BCR: the Baskets the user can see and the Benchmarks, ranked by Vigor day
 * by day. Given the ranking rows its filters keep, only those show, ranked
 * among themselves.
 */
export const BcrChart = observer(function BcrChart({
  version = 0,
  rows = null,
}: {
  /** Bumped when the Baskets change (created, renamed, deleted, new members), to reload. */
  version?: number
  /** The Basket ranking rows to show; every Basket and Benchmark when null. */
  rows?: readonly RankingRow[] | null
}) {
  const rankingStore = useVigorRankingStore()

  useEffect(() => {
    rankingStore.load(BCR)
  }, [rankingStore, version])

  const subset = useMemo(() => (rows ? new Set(rows.map(bcrSeriesId)) : null), [rows])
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
      subset={subset}
    />
  )
})
