import type { TickerDTO } from '../../types/ticker'
import type { Ticker } from './types'
import { Decimal } from '../shared/Decimal'

export function mapTicker(dto: TickerDTO): Ticker {
  return {
    symbol: dto.symbol,
    name: dto.name,
    currency: dto.currency,
    priceHint: dto.price_hint,
    probability: dto.probability !== null ? Decimal.from(dto.probability) : null,
    trendMeanGrowth: dto.trend_mean_growth,
    trendStdDeviation: dto.trend_std_deviation,
    bias: dto.bias,
    horizon: dto.horizon,
    beta: dto.beta,
    strategyId: dto.strategy_id,
    instrumentType: dto.instrument_type,
    listingCountry: dto.listing_country,
    assetClassOverride: dto.asset_class_override,
    tradingViewCode: dto.tradingview_code ?? null,
    isin: dto.isin ?? null,
    description: dto.description ?? null,
  }
}
