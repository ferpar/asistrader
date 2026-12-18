import type { Vigor } from './types'

export interface IVigorRepository {
  /** Each instrument's Vigor today, keyed by upper-cased symbol. */
  fetchVigor(symbols: string[]): Promise<Record<string, Vigor>>
}
