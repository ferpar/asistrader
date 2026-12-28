import type {
  CleanMomentum,
  DatedClose,
  LinearRegressionStructure,
  MomentumScore,
  PriceChanges,
  RsiIndicator,
  SmaStructure,
} from '../radar/types'

export interface Benchmark {
  symbol: string
  name: string | null
  currency: string | null
  /** Its Market: ISO-2 country of the listing, null while unknown. */
  listingCountry: string | null
  /** The index's TradingView Code (`EXCHANGE:SYMBOL`, e.g. `BME:IBC`). */
  tradingViewCode: string | null
  isin: string | null
  description: string | null
}

export interface BenchmarkIndicators {
  symbol: string
  name: string | null
  currentPrice: number | null
  sma: SmaStructure
  priceChanges: PriceChanges
  linearRegression: LinearRegressionStructure
  rsi: RsiIndicator
  momentum: MomentumScore
  cleanMomentum: CleanMomentum
  datedCloses: DatedClose[]
  error: string | null
}
