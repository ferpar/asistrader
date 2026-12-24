import { TradeStore } from '../domain/trade/TradeStore'
import { LiveMetricsStore } from '../domain/trade/LiveMetricsStore'
import { TradeMetricsStore } from '../domain/trade/TradeMetricsStore'
import type { ITradeRepository } from '../domain/trade/ITradeRepository'
import type { IStrategyRepository } from '../domain/strategy/IStrategyRepository'
import type { IMarketDataRepository } from '../domain/marketData/IMarketDataRepository'
import { TickerStore } from '../domain/ticker/TickerStore'
import { FundStore } from '../domain/fund/FundStore'
import { FxStore } from '../domain/fx/FxStore'
import { RadarStore } from '../domain/radar/RadarStore'
import { IndicatorStore } from '../domain/radar/IndicatorStore'
import { BenchmarkStore } from '../domain/benchmark/BenchmarkStore'
import { BenchmarkOverlayStore } from '../domain/benchmark/BenchmarkOverlayStore'
import { IrrStore } from '../domain/irr/IrrStore'
import { AuthStore } from '../domain/auth/AuthStore'
import { RouterStore } from '../domain/router/RouterStore'
import { BasketStore } from '../domain/basket/BasketStore'
import { BasketDetailStore } from '../domain/basket/BasketDetailStore'
import { BasketOverlayStore } from '../domain/basket/BasketOverlayStore'
import { PortfolioStore } from '../domain/portfolio/PortfolioStore'
import { ConvictionStore } from '../domain/conviction/ConvictionStore'
import { VigorStore } from '../domain/vigor/VigorStore'
import { VigorRankingStore } from '../domain/vigor/VigorRankingStore'
import { VigorThresholdStore } from '../domain/grade/VigorThresholdStore'
import { ApiKeyStore } from '../domain/apiKey/ApiKeyStore'
import { SimulationStore } from '../domain/simulation/SimulationStore'
import { SimulationPlayStore } from '../domain/simulation/SimulationPlayStore'
import { SelectionRuleStore } from '../domain/selectionRule/SelectionRuleStore'

export interface AppContainer {
  authStore: AuthStore
  routerStore: RouterStore
  tradeStore: TradeStore
  tradeRepo: ITradeRepository
  liveMetricsStore: LiveMetricsStore
  tradeMetricsStore: TradeMetricsStore
  strategyRepo: IStrategyRepository
  marketDataRepo: IMarketDataRepository
  tickerStore: TickerStore
  fundStore: FundStore
  fxStore: FxStore
  radarStore: RadarStore
  indicatorStore: IndicatorStore
  benchmarkStore: BenchmarkStore
  benchmarkOverlayStore: BenchmarkOverlayStore
  irrStore: IrrStore
  basketStore: BasketStore
  basketDetailStore: BasketDetailStore
  basketOverlayStore: BasketOverlayStore
  portfolioStore: PortfolioStore
  convictionStore: ConvictionStore
  vigorStore: VigorStore
  vigorRankingStore: VigorRankingStore
  vigorThresholdStore: VigorThresholdStore
  apiKeyStore: ApiKeyStore
  simulationStore: SimulationStore
  simulationPlayStore: SimulationPlayStore
  selectionRuleStore: SelectionRuleStore
}
