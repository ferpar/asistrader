export interface TickerDTO {
  symbol: string
  name: string | null
  currency: string | null
  price_hint: number | null
  probability: number | null
  trend_mean_growth: number | null
  trend_std_deviation: number | null
  bias: 'long' | 'short' | 'neutral' | null
  horizon: string | null
  beta: 'low' | 'medium' | 'high' | null
  strategy_id: number | null
  instrument_type: string | null
  listing_country: string | null
  asset_class_override: 'domestic_stock' | 'international_stock' | 'etf' | null
  tradingview_code: string | null
  isin: string | null
  description: string | null
}

export interface TickerListResponse {
  tickers: TickerDTO[]
  count: number
}

export interface TickerSuggestion {
  symbol: string
  name: string | null
  exchange: string | null
  type: string | null
}

export interface TickerSearchResponse {
  suggestions: TickerSuggestion[]
  query: string
}

export interface TickerCreateRequest {
  symbol: string
}

export interface TickerResponse {
  ticker: TickerDTO
  message: string
}

export interface TickerCreateResponse {
  ticker: TickerDTO
  message: string
}

export interface TickerPriceResponse {
  symbol: string
  price: number | null
  currency: string | null
  valid: boolean
  /** When the Quote was taken (ISO 8601, UTC). Null/absent when unpriced or unknown. */
  as_of?: string | null
}
