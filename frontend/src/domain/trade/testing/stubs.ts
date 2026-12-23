import { ITradeRepository, IPriceProvider, DetectionResponse } from '../ITradeRepository'

export function createStubTradeRepository(overrides?: Partial<ITradeRepository>): ITradeRepository {
  return {
    fetchTrades: async () => [],
    createTrade: async () => { throw new Error('not implemented') },
    updateTrade: async () => { throw new Error('not implemented') },
    reopenTrade: async () => { throw new Error('not implemented') },
    revertOpenToOrdered: async () => { throw new Error('not implemented') },
    detectTradeHits: async (): Promise<DetectionResponse> => ({
      entryAlerts: [],
      sltpAlerts: [],
      layeredAlerts: [],
      splitAlerts: [],
      result: {
        splitAdjustedCount: 0,
        autoOpenedCount: 0,
        autoClosedCount: 0,
        partialCloseCount: 0,
        conflictCount: 0,
      },
    }),
    fetchDetectionTrace: async () => { throw new Error('not implemented') },
    markExitLevelHit: async () => { throw new Error('not implemented') },
    revertExitLevelHit: async () => { throw new Error('not implemented') },
    dismissAlert: async () => {},
    restoreAlert: async () => {},
    ...overrides,
  }
}

export function createStubPriceProvider(overrides?: Partial<IPriceProvider>): IPriceProvider {
  return {
    fetchBatchPrices: async () => ({}),
    ...overrides,
  }
}
