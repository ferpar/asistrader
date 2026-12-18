import type { Vigor } from './types'

/** Vigor of every kind of series, all by the backend's one formula. */
export interface IVigorRepository {
  /** Each instrument's or Benchmark's Vigor today, keyed by upper-cased symbol. */
  fetchVigor(symbols: string[]): Promise<Record<string, Vigor>>
  /** Every visible Basket's Vigor today, on its Basket Index, keyed by Basket id. */
  fetchBasketVigor(): Promise<Record<number, Vigor>>
  /** A Portfolio's Vigor today, on its Performance Index. */
  fetchPortfolioVigor(portfolioId: number): Promise<Vigor>
}
