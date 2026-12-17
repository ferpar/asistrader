import type { Benchmark } from '../../domain/benchmark/types'
import type { Basket } from '../../domain/basket/types'
import type { LevelPoint } from '../../domain/shared/rebase'
import type { LevelSeries } from './RebasedLineChart'
import {
  basketKey,
  basketOverlayColor,
  indexKey,
  indexOverlayColor,
  isPicked,
  type OverlaySelection,
} from './overlayColors'

/** What the user picked to overlay, and the series to draw for each pick. */
export interface OverlayPicks {
  benchmarks: Benchmark[]
  benchmarkSeries: Record<string, LevelPoint[]>
  baskets?: Basket[]
  basketSeries?: Record<number, LevelPoint[]>
  selection: OverlaySelection
}

/**
 * The series of a rebased chart: the charted index first, then the picked
 * indices, then the picked Baskets (dashed). Colours come from the selection
 * (by pick order, or fixed by place in list), the same ones the chips show.
 */
export function overlaySeries(primary: LevelSeries, picks: OverlayPicks): LevelSeries[] {
  const { selection } = picks
  const benchmarks = picks.benchmarks.flatMap((b, listIndex) =>
    isPicked(selection, indexKey(b.symbol))
      ? [
          {
            key: b.symbol,
            label: b.name ?? b.symbol,
            color: indexOverlayColor(selection, b.symbol, listIndex),
            points: picks.benchmarkSeries[b.symbol] ?? [],
          },
        ]
      : [],
  )
  const baskets = (picks.baskets ?? []).flatMap((b, listIndex) =>
    isPicked(selection, basketKey(b.id))
      ? [
          {
            key: `basket:${b.id}`,
            label: b.name,
            color: basketOverlayColor(selection, b.id, listIndex),
            dashed: true,
            points: picks.basketSeries?.[b.id] ?? [],
          },
        ]
      : [],
  )
  return [primary, ...benchmarks, ...baskets]
}
