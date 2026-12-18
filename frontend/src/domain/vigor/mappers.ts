import type { Vigor, VigorHistory, VigorMetricKey, VigorSeriesKind } from './types'

export interface VigorMetricDTO {
  key: 'trend_rate' | 'bullish' | 'divergence' | 'rsi_band' | 'change'
  value: number | null
  normalized: number | null
  weight: number
  contribution: number | null
}

export interface VigorDTO {
  score: number | null
  as_of: string | null
  metrics: VigorMetricDTO[]
}

export interface VigorResponseDTO {
  data: Record<string, VigorDTO>
}

const METRIC_KEYS: Record<VigorMetricDTO['key'], VigorMetricKey> = {
  trend_rate: 'trendRate',
  bullish: 'bullish',
  divergence: 'divergence',
  rsi_band: 'rsiBand',
  change: 'change',
}

export function mapVigor(dto: VigorDTO): Vigor {
  return {
    score: dto.score,
    asOf: dto.as_of,
    metrics: dto.metrics.map((m) => ({
      key: METRIC_KEYS[m.key],
      value: m.value,
      normalized: m.normalized,
      weight: m.weight,
      contribution: m.contribution,
    })),
  }
}

export interface VigorHistorySeriesDTO {
  kind: VigorSeriesKind
  key: string
  name: string | null
  vigor: (number | null)[]
  rank: (number | null)[]
  through: string | null
}

export interface VigorHistoryDTO {
  start: string
  end: string
  dates: string[]
  series: VigorHistorySeriesDTO[]
}

/** A series without a name (an instrument the tickers table doesn't name) goes by its key. */
export function mapVigorHistory(dto: VigorHistoryDTO): VigorHistory {
  return {
    start: dto.start,
    end: dto.end,
    dates: dto.dates,
    series: dto.series.map((s) => ({
      kind: s.kind,
      key: s.key,
      name: s.name ?? s.key,
      vigor: s.vigor,
      rank: s.rank,
      through: s.through,
    })),
  }
}
