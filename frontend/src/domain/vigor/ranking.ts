/**
 * The pure logic behind the Vigor ranking charts (BCR and TTRR): re-ranking
 * a subset of a ranked Vigor history among itself, windowing it, ordering its series by today's rank or by their
 * rank's 20-day moving average, the top-N cut, the highlight state and the
 * placement of the names on the right.
 */
import type { VigorHistory, VigorHistorySeries, VigorSeriesKind } from './types'

export type RankingWindow = '1M' | '3M' | '6M' | '1Y'
export const RANKING_WINDOWS: readonly RankingWindow[] = ['1M', '3M', '6M', '1Y']
export const DEFAULT_WINDOW: RankingWindow = '3M'

/** How the names are ordered: today's rank, or the rank's 20-day moving average. */
export type RankingOrder = 'today' | 'ma20'
export const RANKING_ORDERS: readonly RankingOrder[] = ['today', 'ma20']
export const DEFAULT_ORDER: RankingOrder = 'today'

/** Days in the rank's moving average. */
export const MA_DAYS = 20
/** How many series show before "show more". */
export const DEFAULT_TOP = 10

const WINDOW_MONTHS: Record<RankingWindow, number> = { '1M': 1, '3M': 3, '6M': 6, '1Y': 12 }

const pad = (n: number): string => String(n).padStart(2, '0')

/** The first ISO day of `window` ending on `end`: the same day `n` months earlier (clamped to month end). */
export function windowStart(end: string, window: RankingWindow): string {
  const [y, m, d] = end.split('-').map(Number)
  const months = y * 12 + (m - 1) - WINDOW_MONTHS[window]
  const year = Math.floor(months / 12)
  const month = months % 12
  const lastDay = new Date(Date.UTC(year, month + 1, 0)).getUTCDate()
  return `${year}-${pad(month + 1)}-${pad(Math.min(d, lastDay))}`
}

/** A series' rank on the last day of its history; null if unranked that day. */
export function todayRank(ranks: readonly (number | null)[]): number | null {
  return ranks.length === 0 ? null : ranks[ranks.length - 1]
}

/**
 * The mean of a series' ranks over its last `days` days, skipping the days it
 * is unranked; null when it is unranked on all of them.
 */
export function movingAverageRank(ranks: readonly (number | null)[], days = MA_DAYS): number | null {
  const recent = ranks.slice(-days).filter((r): r is number => r !== null)
  if (recent.length === 0) return null
  return recent.reduce((sum, r) => sum + r, 0) / recent.length
}

/** One series as a ranking chart draws it. */
export interface RankedSeries {
  /** Unique across kinds: `basket:3`, `benchmark:^GSPC`, `instrument:AAPL`. */
  id: string
  kind: VigorSeriesKind
  name: string
  /** Rank and Vigor per day of the window (aligned with the view's `dates`). */
  rank: (number | null)[]
  vigor: (number | null)[]
  /** Rank on the history's last day (today), over the whole history. */
  todayRank: number | null
  /** The rank's 20-day moving average up to today. */
  maRank: number | null
}

export const seriesId = (s: Pick<VigorHistorySeries, 'kind' | 'key'>): string => `${s.kind}:${s.key}`

/** Nulls sort after every number. */
function compareNullable(a: number | null, b: number | null): number {
  if (a === null || b === null) return a === b ? 0 : a === null ? 1 : -1
  return a - b
}

/**
 * Orders series best first: by today's rank or by the 20-day average rank,
 * then by the other, then by name. Unranked series go last.
 */
export function orderSeries<T extends Pick<RankedSeries, 'name' | 'todayRank' | 'maRank'>>(
  series: readonly T[],
  order: RankingOrder,
): T[] {
  const primary = (s: T) => (order === 'today' ? s.todayRank : s.maRank)
  const secondary = (s: T) => (order === 'today' ? s.maRank : s.todayRank)
  return [...series].sort(
    (a, b) =>
      compareNullable(primary(a), primary(b)) ||
      compareNullable(secondary(a), secondary(b)) ||
      a.name.localeCompare(b.name),
  )
}

// --- Subsets -----------------------------------------------------------------

/**
 * One day's ranks from its Vigor scores, as the server ranks them: rank 1 for
 * the highest, equal scores share the best rank and the next one skips past
 * them (1, 2, 2, 4). No Vigor, no rank.
 */
export function competitionRanks(scores: readonly (number | null)[]): (number | null)[] {
  return scores.map((s) => (s === null ? null : 1 + scores.filter((o) => o !== null && o > s).length))
}

/**
 * The series of `history` whose ids (`seriesId`) are in `ids`, re-ranked
 * among themselves day by day by that day's Vigor, so their ranks run 1…N
 * within the subset. Series keep their history order.
 */
export function subsetHistory(history: VigorHistory, ids: ReadonlySet<string>): VigorHistory {
  const series = history.series.filter((s) => ids.has(seriesId(s)))
  const byDay = history.dates.map((_, d) => competitionRanks(series.map((s) => s.vigor[d] ?? null)))
  return { ...history, series: series.map((s, i) => ({ ...s, rank: byDay.map((ranks) => ranks[i]) })) }
}

/** What a ranking chart shows for one window and ordering. */
export interface RankingView {
  /** The window's days. */
  dates: string[]
  /** The series ranked on some day of the window, ordered. */
  ranked: RankedSeries[]
  /** The series never ranked in the window (no Vigor history yet). */
  unranked: VigorHistorySeries[]
}

/**
 * The window of `history` ending today, its series ordered by `order`.
 * Today's rank and the moving average read the whole history, so a short
 * window still averages 20 days.
 */
export function rankingView(history: VigorHistory, window: RankingWindow, order: RankingOrder): RankingView {
  const last = history.dates[history.dates.length - 1]
  if (last === undefined) return { dates: [], ranked: [], unranked: [...history.series] }
  const start = windowStart(last, window)
  const from = history.dates.findIndex((d) => d >= start)
  const ranked: RankedSeries[] = []
  const unranked: VigorHistorySeries[] = []
  for (const s of history.series) {
    const rank = s.rank.slice(from)
    if (rank.every((r) => r === null)) {
      unranked.push(s)
      continue
    }
    ranked.push({
      id: seriesId(s),
      kind: s.kind,
      name: s.name,
      rank,
      vigor: s.vigor.slice(from),
      todayRank: todayRank(s.rank),
      maRank: movingAverageRank(s.rank),
    })
  }
  return { dates: history.dates.slice(from), ranked: orderSeries(ranked, order), unranked }
}

/** The first `n` items, or all of them when `n` is null ("show more"). */
export function topN<T>(items: readonly T[], n: number | null): T[] {
  return n === null ? [...items] : items.slice(0, n)
}

// --- Highlight ---------------------------------------------------------------

/** Highlights `id`, or un-highlights it when it already is; several can be highlighted. */
export function toggleHighlight(highlighted: readonly string[], id: string): string[] {
  return highlighted.includes(id) ? highlighted.filter((h) => h !== id) : [...highlighted, id]
}

export type Emphasis = 'normal' | 'highlighted' | 'dimmed'

/**
 * How a shown line is drawn. With nothing highlighted, or only series that
 * aren't shown, every line is normal; otherwise the highlighted stand out and
 * the rest dim.
 */
export function emphasisOf(highlighted: readonly string[], shownIds: readonly string[], id: string): Emphasis {
  const active = highlighted.filter((h) => shownIds.includes(h))
  if (active.length === 0) return 'normal'
  return active.includes(id) ? 'highlighted' : 'dimmed'
}

// --- Names on the right ------------------------------------------------------

/**
 * Where each name goes: as near its `desired` position (its line's end) as
 * it can, keeping the given order and at least `gap` apart, within
 * [min, max] when they fit.
 */
export function layoutLabels(desired: readonly number[], gap: number, min: number, max: number): number[] {
  const placed: number[] = []
  desired.forEach((want, i) => {
    placed.push(Math.max(want, i === 0 ? min : placed[i - 1] + gap))
  })
  for (let i = placed.length - 1; i >= 0; i--) {
    const ceiling = i === placed.length - 1 ? max : placed[i + 1] - gap
    placed[i] = Math.max(min, Math.min(placed[i], ceiling))
  }
  return placed
}
