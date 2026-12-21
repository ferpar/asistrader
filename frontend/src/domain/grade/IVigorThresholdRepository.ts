import type { VigorThreshold } from './types'

/** Where a Vigor Threshold applies: one Portfolio's Holdings, or one Basket's members. */
export type VigorThresholdScope = { kind: 'portfolio'; id: number } | { kind: 'basket'; id: number }

export interface IVigorThresholdRepository {
  /** The signed-in user's Vigor Threshold for the scope (the default when never set). */
  fetchThreshold(scope: VigorThresholdScope): Promise<VigorThreshold>
  setThreshold(scope: VigorThresholdScope, threshold: VigorThreshold): Promise<VigorThreshold>
}
