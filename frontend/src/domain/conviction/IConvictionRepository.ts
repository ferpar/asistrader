import type { Conviction, ConvictionValue } from './types'

export interface IConvictionRepository {
  /** The signed-in user's Conviction about every instrument they have rated. */
  fetchConvictions(): Promise<Conviction[]>
  /** Set the Conviction about `symbol`, or clear it with null; returns it with its history. */
  setConviction(symbol: string, value: ConvictionValue | null): Promise<Conviction>
}
