import { getAccessToken } from '../utils/tokenStorage'
import { HttpTradeRepository, HttpPriceProvider } from '../domain/trade/HttpTradeRepository'
import { TradeStore } from '../domain/trade/TradeStore'
import { LiveMetricsStore } from '../domain/trade/LiveMetricsStore'
import { TradeMetricsStore } from '../domain/trade/TradeMetricsStore'
import { HttpStrategyRepository } from '../domain/strategy/HttpStrategyRepository'
import { HttpMarketDataRepository } from '../domain/marketData/HttpMarketDataRepository'
import { HttpTickerRepository } from '../domain/ticker/HttpTickerRepository'
import { TickerStore } from '../domain/ticker/TickerStore'
import { HttpFundRepository } from '../domain/fund/HttpFundRepository'
import { FundStore } from '../domain/fund/FundStore'
import { HttpFxRepository } from '../domain/fx/HttpFxRepository'
import { FxStore } from '../domain/fx/FxStore'
import { HttpRadarRepository } from '../domain/radar/HttpRadarRepository'
import { HttpRadarPresetRepository } from '../domain/radar/HttpRadarPresetRepository'
import { RadarStore } from '../domain/radar/RadarStore'
import { IndicatorStore } from '../domain/radar/IndicatorStore'
import { HttpBenchmarkRepository } from '../domain/benchmark/HttpBenchmarkRepository'
import { BenchmarkStore } from '../domain/benchmark/BenchmarkStore'
import { BenchmarkOverlayStore } from '../domain/benchmark/BenchmarkOverlayStore'
import { HttpIrrRepository } from '../domain/irr/HttpIrrRepository'
import { IrrStore } from '../domain/irr/IrrStore'
import { AuthStore } from '../domain/auth/AuthStore'
import { RouterStore } from '../domain/router/RouterStore'
import { HttpBasketRepository } from '../domain/basket/HttpBasketRepository'
import { BasketStore } from '../domain/basket/BasketStore'
import { BasketDetailStore } from '../domain/basket/BasketDetailStore'
import { BasketOverlayStore } from '../domain/basket/BasketOverlayStore'
import { HttpPortfolioRepository } from '../domain/portfolio/HttpPortfolioRepository'
import { PortfolioStore } from '../domain/portfolio/PortfolioStore'
import { HttpConvictionRepository } from '../domain/conviction/HttpConvictionRepository'
import { ConvictionStore } from '../domain/conviction/ConvictionStore'
import { HttpVigorThresholdRepository } from '../domain/grade/HttpVigorThresholdRepository'
import { VigorThresholdStore } from '../domain/grade/VigorThresholdStore'
import { HttpVigorRepository } from '../domain/vigor/HttpVigorRepository'
import { VigorStore } from '../domain/vigor/VigorStore'
import { VigorRankingStore } from '../domain/vigor/VigorRankingStore'
import { HttpApiKeyRepository } from '../domain/apiKey/HttpApiKeyRepository'
import { ApiKeyStore } from '../domain/apiKey/ApiKeyStore'
import { HttpSimulationRepository } from '../domain/simulation/HttpSimulationRepository'
import { SimulationStore } from '../domain/simulation/SimulationStore'
import { HttpSimulationPlayRepository } from '../domain/simulation/HttpSimulationPlayRepository'
import { SimulationPlayStore } from '../domain/simulation/SimulationPlayStore'
import { HttpSelectionRuleRepository } from '../domain/selectionRule/HttpSelectionRuleRepository'
import { SelectionRuleStore } from '../domain/selectionRule/SelectionRuleStore'
import { AppContainer } from './types'

export function createAppContainer(): AppContainer {
  const baseUrl = import.meta.env.VITE_API_URL || ''
  const authStore = new AuthStore()
  const routerStore = new RouterStore()
  const tradeRepo = new HttpTradeRepository(baseUrl, getAccessToken)
  const priceProvider = new HttpPriceProvider(baseUrl, getAccessToken)
  const tradeStore = new TradeStore(tradeRepo)
  const liveMetricsStore = new LiveMetricsStore(tradeStore, priceProvider)
  const strategyRepo = new HttpStrategyRepository(baseUrl, getAccessToken)
  const marketDataRepo = new HttpMarketDataRepository(baseUrl, getAccessToken)
  const tickerRepo = new HttpTickerRepository(baseUrl, getAccessToken)
  const tickerStore = new TickerStore(tickerRepo)
  const fxRepo = new HttpFxRepository(baseUrl, getAccessToken)
  const fxStore = new FxStore(fxRepo)
  const fundRepo = new HttpFundRepository(baseUrl, getAccessToken)
  const fundStore = new FundStore(fundRepo, fxStore)
  const tradeMetricsStore = new TradeMetricsStore(
    tradeStore,
    liveMetricsStore,
    fundStore,
    fxStore,
  )
  const benchmarkRepo = new HttpBenchmarkRepository(baseUrl, getAccessToken)
  const benchmarkStore = new BenchmarkStore(benchmarkRepo)
  const benchmarkOverlayStore = new BenchmarkOverlayStore(benchmarkRepo)
  const radarRepo = new HttpRadarRepository(baseUrl, getAccessToken)
  const radarPresetRepo = new HttpRadarPresetRepository(baseUrl, getAccessToken)
  const indicatorStore = new IndicatorStore(radarRepo)
  const radarStore = new RadarStore(benchmarkRepo, radarPresetRepo)
  const irrRepo = new HttpIrrRepository(baseUrl, getAccessToken)
  const irrStore = new IrrStore(irrRepo)
  const basketRepo = new HttpBasketRepository(baseUrl, getAccessToken)
  const vigorRepo = new HttpVigorRepository(baseUrl, getAccessToken)
  const basketStore = new BasketStore(basketRepo, benchmarkOverlayStore, vigorRepo)
  const basketDetailStore = new BasketDetailStore(basketRepo, benchmarkOverlayStore)
  const basketOverlayStore = new BasketOverlayStore(basketRepo)
  const portfolioRepo = new HttpPortfolioRepository(baseUrl, getAccessToken)
  const portfolioStore = new PortfolioStore(portfolioRepo, vigorRepo)
  const convictionRepo = new HttpConvictionRepository(baseUrl, getAccessToken)
  const convictionStore = new ConvictionStore(convictionRepo)
  const vigorStore = new VigorStore(vigorRepo)
  const vigorRankingStore = new VigorRankingStore(vigorRepo)
  const vigorThresholdStore = new VigorThresholdStore(new HttpVigorThresholdRepository(baseUrl, getAccessToken))
  const apiKeyStore = new ApiKeyStore(new HttpApiKeyRepository(baseUrl, getAccessToken))
  const simulationStore = new SimulationStore(new HttpSimulationRepository(baseUrl, getAccessToken))
  const simulationPlayStore = new SimulationPlayStore(new HttpSimulationPlayRepository(baseUrl, getAccessToken))
  const selectionRuleStore = new SelectionRuleStore(
    new HttpSelectionRuleRepository(baseUrl, getAccessToken),
    radarPresetRepo,
  )
  return {
    authStore,
    routerStore,
    tradeStore,
    tradeRepo,
    liveMetricsStore,
    tradeMetricsStore,
    strategyRepo,
    marketDataRepo,
    tickerStore,
    fundStore,
    fxStore,
    radarStore,
    indicatorStore,
    benchmarkStore,
    benchmarkOverlayStore,
    irrStore,
    basketStore,
    basketDetailStore,
    basketOverlayStore,
    portfolioStore,
    convictionStore,
    vigorStore,
    vigorRankingStore,
    vigorThresholdStore,
    apiKeyStore,
    simulationStore,
    simulationPlayStore,
    selectionRuleStore,
  }
}
