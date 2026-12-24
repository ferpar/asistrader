import { createContext, useContext, useRef, ReactNode } from 'react'
import { AppContainer } from './types'
import { createAppContainer } from './AppContainer'

const ContainerCtx = createContext<AppContainer | null>(null)

export function ContainerProvider({
  children,
  container,
}: {
  children: ReactNode
  /** Inject a pre-built container — used by tests. */
  container?: AppContainer
}) {
  const containerRef = useRef<AppContainer | null>(container ?? null)
  if (containerRef.current === null) {
    containerRef.current = createAppContainer()
  }
  return (
    <ContainerCtx.Provider value={containerRef.current}>
      {children}
    </ContainerCtx.Provider>
  )
}

export function useContainer(): AppContainer {
  const container = useContext(ContainerCtx)
  if (!container) {
    throw new Error('useContainer must be used within a ContainerProvider')
  }
  return container
}

export function useAuthStore() {
  return useContainer().authStore
}

export function useRouterStore() {
  return useContainer().routerStore
}

export function useTradeStore() {
  return useContainer().tradeStore
}

export function useTradeRepo() {
  return useContainer().tradeRepo
}

export function useLiveMetricsStore() {
  return useContainer().liveMetricsStore
}

export function useTradeMetricsStore() {
  return useContainer().tradeMetricsStore
}

export function useStrategyRepo() {
  return useContainer().strategyRepo
}

export function useMarketDataRepo() {
  return useContainer().marketDataRepo
}

export function useTickerStore() {
  return useContainer().tickerStore
}

export function useFundStore() {
  return useContainer().fundStore
}

export function useFxStore() {
  return useContainer().fxStore
}

export function useRadarStore() {
  return useContainer().radarStore
}

export function useIndicatorStore() {
  return useContainer().indicatorStore
}

export function useVigorStore() {
  return useContainer().vigorStore
}

export function useVigorRankingStore() {
  return useContainer().vigorRankingStore
}

export function useBenchmarkStore() {
  return useContainer().benchmarkStore
}

export function useBenchmarkOverlayStore() {
  return useContainer().benchmarkOverlayStore
}

export function useIrrStore() {
  return useContainer().irrStore
}

export function useBasketStore() {
  return useContainer().basketStore
}

export function useBasketDetailStore() {
  return useContainer().basketDetailStore
}

export function useBasketOverlayStore() {
  return useContainer().basketOverlayStore
}

export function usePortfolioStore() {
  return useContainer().portfolioStore
}

export function useConvictionStore() {
  return useContainer().convictionStore
}

export function useVigorThresholdStore() {
  return useContainer().vigorThresholdStore
}

export function useApiKeyStore() {
  return useContainer().apiKeyStore
}

export function useSimulationStore() {
  return useContainer().simulationStore
}

export function useSimulationPlayStore() {
  return useContainer().simulationPlayStore
}

export function useSelectionRuleStore() {
  return useContainer().selectionRuleStore
}
