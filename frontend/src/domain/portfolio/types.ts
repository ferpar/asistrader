import type { Decimal } from '../shared/Decimal'
import type { BasketKind } from '../basket/types'

/** A named collection of long-term Holdings, separate from Trades (ADR 0001). */
export interface Portfolio {
  id: number
  name: string
  /** Fixed at creation; every figure of the Portfolio is expressed in it. */
  currency: string
  createdAt: Date
  updatedAt: Date
}

export type TradeKind = 'buy' | 'sell'
/** Money moved into or out of the Portfolio's Cash. */
export type MoneyKind = 'deposit' | 'withdrawal'
export type TransactionKind = TradeKind | MoneyKind

export const TRANSACTION_KIND_LABELS: Record<TransactionKind, string> = {
  buy: 'Buy',
  sell: 'Sell',
  deposit: 'Deposit',
  withdrawal: 'Withdrawal',
}

export const movesMoney = (kind: TransactionKind): kind is MoneyKind =>
  kind === 'deposit' || kind === 'withdrawal'

/**
 * The session of a Buy or Sell: its ticker's last stored bar on or before
 * its date (a weekend's is the Friday before), with prices in the basis of
 * that date (a later split multiplied back), as the broker would have
 * reported them. A value the market data lacks is null.
 */
export interface SessionPrices {
  date: Date
  close: number | null
  low: number | null
  high: number | null
}

/** What the market did for a Buy or Sell of a ticker on a date. */
export interface TransactionSession {
  session: SessionPrices | null
  /** Stored rate from the ticker's currency into the Portfolio's; null when none is stored. */
  fxRate: number | null
}

/**
 * A dated Transaction. A Buy or Sell has the units and price as entered
 * (splits are applied automatically by the backend); price and fees are in
 * the instrument's currency. A Deposit or Withdrawal has only `amount`, in
 * the Portfolio's currency (ticker, units and price are null).
 */
export interface PortfolioTransaction {
  id: number
  kind: TransactionKind
  date: Date
  ticker: string | null
  units: Decimal | null
  price: Decimal | null
  fees: Decimal
  /** Instrument → Portfolio currency rate entered by the user, if any. */
  fxRate: Decimal | null
  /** A Deposit's or Withdrawal's amount; null for a Buy or Sell. */
  amount: Decimal | null
  note: string | null
  /** A Buy's or Sell's session; null for a Deposit or Withdrawal, without a
   *  bar on or before its date, or when market data was unavailable. */
  session: SessionPrices | null
}

/** A Transaction as entered by the user, to record or to replace one. */
export type TransactionInput =
  | {
      kind: TradeKind
      date: string
      ticker: string
      units: number
      price: number
      fees: number
      fxRate?: number
    }
  | {
      kind: MoneyKind
      date: string
      /** In the Portfolio's currency. */
      amount: number
      note?: string
    }

/** What happened to one CSV data row; `row` is its line number (header = 1). */
export type ImportRowResult =
  | { row: number; status: 'created'; transaction: PortfolioTransaction }
  | { row: number; status: 'error'; error: string }
  /** Would have been recorded, but another row failed, so nothing was. */
  | { row: number; status: 'valid' }

/** Outcome of a CSV import, all or nothing: every row is created, or none is
 * and `failed` rows carry their reason. */
export interface ImportResult {
  rows: ImportRowResult[]
  created: number
  failed: number
}

/**
 * One business day of a Portfolio's history, money in Portfolio currency.
 * Plain numbers rather than Decimal: these rows feed charts, not arithmetic.
 */
export interface PortfolioHistoryRow {
  /** ISO date (YYYY-MM-DD). */
  date: string
  invested: number
  /** Holdings only: excludes Cash. */
  portfolioValue: number
  /** At the close of this day (ADR 0007). */
  cash: number
  /** Portfolio Value plus Cash. */
  totalValue: number
  /** Accumulated up to and including this day. */
  implicitFunding: number
  unrealizedGain: number
  unrealizedGainPct: number | null
  /** Cumulative up to and including this day. */
  realizedGain: number
  totalGain: number
  /** Calendar days; null when no Lots remain. */
  weightedDaysOpen: number | null
  /**
   * Time-weighted Performance Index: 100 on the first Transaction's day, each
   * day's return net of that day's Buys and Sells; flat while nothing is held.
   */
  performanceIndex: number
  /** The Simple TIR KPI as it was on this day; null when undefined. */
  simpleTir: number | null
  /**
   * The XIRR KPI as it was on this day; null until the first Buy is 30 days
   * old, or when undefined.
   */
  xirr: number | null
}

/** A Portfolio's daily history: one row per business day from its first Transaction. */
export interface PortfolioHistory {
  currency: string
  rows: PortfolioHistoryRow[]
}

/** An Asset Class a ticker can be assigned to by override. */
export type AssetClassChoice = 'domestic_stock' | 'international_stock' | 'etf'

/**
 * How a Holding is grouped: override, else ETF, else Domestic / International
 * Stock by listing country vs the user's Home Market. `unclassified` when the
 * ticker's metadata is unknown and no override is set.
 */
export type AssetClass = AssetClassChoice | 'unclassified'

export const ASSET_CLASS_LABELS: Record<AssetClass, string> = {
  domestic_stock: 'Domestic Stock',
  international_stock: 'International Stock',
  etf: 'ETF',
  unclassified: 'Unclassified',
}

/** Subtotals of the Holdings in one Asset Class; money in Portfolio currency. */
export interface AssetClassSubtotal {
  assetClass: AssetClass
  count: number
  invested: Decimal
  portfolioValue: Decimal
  unrealizedGain: Decimal
  unrealizedGainPct: number | null
  /** Over the class's Lots; null without Lots. */
  weightedDaysOpen: number | null
  /** Share of Portfolio Value. */
  weight: number | null
  tickers: string[]
}

/**
 * What remains of one Buy: units (split-adjusted) and `buyPrice` in the
 * instrument's currency, in the same split-adjusted basis; money in
 * Portfolio currency. A Holding's Lots add up to it.
 */
export interface Lot {
  date: Date
  units: Decimal
  buyPrice: Decimal
  cost: Decimal
  value: Decimal
  unrealizedGain: Decimal
  unrealizedGainPct: number | null
  /** Calendar days since the Buy. */
  daysOpen: number
  /** Annualised compound return from its cost to today's value; null under 30 days old. */
  xirr: number | null
}

/** One instrument's Holding; money in Portfolio currency except `lastPrice`. */
export interface Holding {
  ticker: string
  name: string | null
  currency: string
  units: Decimal
  cost: Decimal
  value: Decimal
  weight: number | null
  unrealizedGain: Decimal
  unrealizedGainPct: number | null
  lastPrice: Decimal
  lastPriceDate: Date
  assetClass: AssetClass
  /** The ticker's global override, when set. */
  assetClassOverride: AssetClassChoice | null
  /** Cost-weighted age of this Holding's Lots in calendar days. */
  weightedDaysOpen: number | null
  /**
   * XIRR over the ticker's Buys and Sells plus today's value; null when its
   * oldest remaining Lot is under 30 days old or no solution exists.
   */
  xirr: number | null
  /** Remaining Lots, oldest first. */
  lots: Lot[]
  /** The Baskets visible to the user that contain this instrument, curated first. */
  baskets: HoldingBasket[]
}

/** A Basket a Holding's instrument belongs to (links to its detail page). */
export interface HoldingBasket {
  id: number
  name: string
  kind: BasketKind
}

export interface PortfolioSummary {
  currency: string
  asOf: Date
  invested: Decimal
  portfolioValue: Decimal
  unrealizedGain: Decimal
  unrealizedGainPct: number | null
  /** Accumulated result of Sells: net proceeds minus the consumed Lots' cost. */
  realizedGain: Decimal
  /** Unrealized Gain plus Realized Gain. */
  totalGain: Decimal
  holdings: Holding[]
  /** Calendar-day age of the remaining Lots, weighted by cost; null without Lots. */
  weightedDaysOpen: number | null
  /** Relative Unrealized Gain annualised linearly over Weighted Days Open (fraction). */
  simpleTir: number | null
  /** Annualised money-weighted return over Transaction cash flows (fraction). */
  xirr: number | null
  /** Holdings grouped by Asset Class: one subtotal per non-empty class, in
   *  the order Domestic Stock, International Stock, ETF, Unclassified. */
  assetClasses: AssetClassSubtotal[]
  /** Sell proceeds not yet spent on later Buys (ADR 0007). Never part of
   *  Portfolio Value, the Gains or XIRR. */
  cash: Decimal
  /** What Buys needed beyond the Cash available on their date, treated as
   *  deposited then. Derived from the Transactions, never entered. */
  implicitFunding: Decimal
  /** Portfolio Value plus Cash. */
  totalValue: Decimal
  /** Every Closed Lot, Sell by Sell in date order, oldest Lot first, fully
   *  sold instruments included. Their Realized Gains add up to `realizedGain`. */
  closedLots: ClosedLot[]
  /** Real money moved in and out by Deposits and Withdrawals, to date. */
  deposits: Decimal
  withdrawals: Decimal
}

/**
 * A Lot, or the part of one, consumed by a Sell (FIFO). Units and prices are
 * split-adjusted, prices in the instrument's `currency`; money in Portfolio
 * currency: `cost` is the consumed part of the Lot's cost, `proceeds` the
 * Sell's proceeds net of fees shared by units.
 */
export interface ClosedLot {
  /** The Sell that consumed it. */
  sellTransactionId: number
  ticker: string
  currency: string
  buyDate: Date
  sellDate: Date
  units: Decimal
  buyPrice: Decimal
  sellPrice: Decimal
  cost: Decimal
  proceeds: Decimal
  /** Proceeds minus cost. */
  realizedGain: Decimal
  /** Relative to cost; null without cost. */
  realizedGainPct: number | null
  /** Calendar days from the Buy to the Sell. */
  daysHeld: number
}
