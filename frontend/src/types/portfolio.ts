/** Wire shapes of the /api/portfolios endpoints (snake_case, as the backend sends them). */

export interface PortfolioDTO {
  id: number
  name: string
  currency: string
  created_at: string
  updated_at: string
}

export interface PortfolioListResponseDTO {
  portfolios: PortfolioDTO[]
  count: number
}

export interface PortfolioResponseDTO {
  portfolio: PortfolioDTO
  message: string
}

export interface PortfolioCreateRequest {
  name: string
  currency?: string
}

export type TransactionKindDTO = 'buy' | 'sell' | 'deposit' | 'withdrawal'

export interface PortfolioTransactionDTO {
  id: number
  kind: TransactionKindDTO
  date: string
  /** Null for a Deposit or Withdrawal, as are units and price. */
  ticker: string | null
  units: number | null
  price: number | null
  fees: number
  fx_rate: number | null
  /** A Deposit's or Withdrawal's amount, in Portfolio currency. */
  amount: number | null
  note: string | null
  created_at: string
  /** A Buy's or Sell's session, in the list only (null otherwise). */
  session?: SessionPricesDTO | null
}

/** A ticker's last stored bar on or before a date, its prices in that date's basis. */
export interface SessionPricesDTO {
  date: string
  close: number | null
  low: number | null
  high: number | null
}

export interface TransactionSessionResponseDTO {
  ticker: string
  on: string
  session: SessionPricesDTO | null
  fx_rate: number | null
}

export interface PortfolioTransactionListResponseDTO {
  transactions: PortfolioTransactionDTO[]
  count: number
}

export interface PortfolioTransactionResponseDTO {
  transaction: PortfolioTransactionDTO
  message: string
}

/** Body of POST (create) and PUT (replace) of a Transaction: a Buy or Sell
 *  sends ticker, units, price and fees; a Deposit or Withdrawal sends amount. */
export interface TransactionRequest {
  kind: TransactionKindDTO
  date: string
  ticker?: string
  units?: number
  price?: number
  fees?: number
  fx_rate?: number
  amount?: number
  note?: string
}

/** Daily rows as parallel columns: `column[i]` is the figure at the close of `dates[i]`. */
export interface PortfolioHistoryDTO {
  currency: string
  dates: string[]
  invested: number[]
  portfolio_value: number[]
  cash: number[]
  total_value: number[]
  implicit_funding: number[]
  unrealized_gain: number[]
  unrealized_gain_pct: (number | null)[]
  realized_gain: number[]
  total_gain: number[]
  weighted_days_open: (number | null)[]
  performance_index: number[]
  simple_tir: (number | null)[]
  xirr: (number | null)[]
}

export interface PortfolioImportRequest {
  csv: string
}

export interface PortfolioImportRowResultDTO {
  row: number
  status: 'created' | 'error' | 'valid'
  transaction: PortfolioTransactionDTO | null
  error: string | null
}

export interface PortfolioImportResponseDTO {
  results: PortfolioImportRowResultDTO[]
  created: number
  failed: number
}

/** A Holding's remaining Lot; `buy_price` in the instrument's currency, money in Portfolio currency. */
export interface PortfolioLotDTO {
  date: string
  units: number
  buy_price: number
  cost: number
  value: number
  unrealized_gain: number
  unrealized_gain_pct: number | null
  days_open: number
  xirr: number | null
}

export interface PortfolioHoldingDTO {
  ticker: string
  name: string | null
  currency: string
  units: number
  cost: number
  value: number
  weight: number | null
  unrealized_gain: number
  unrealized_gain_pct: number | null
  last_price: number
  last_price_date: string
  asset_class: AssetClassDTO
  asset_class_override: AssetClassChoiceDTO | null
  weighted_days_open: number | null
  xirr: number | null
  /** Remaining Lots, oldest first. */
  lots: PortfolioLotDTO[]
  /** Visible Baskets (Curated + the user's Personal ones) containing the instrument. */
  baskets: { id: number; name: string; kind: 'curated' | 'personal' }[]
}

export type AssetClassChoiceDTO = 'domestic_stock' | 'international_stock' | 'etf'
export type AssetClassDTO = AssetClassChoiceDTO | 'unclassified'

export interface PortfolioAssetClassDTO {
  asset_class: AssetClassDTO
  count: number
  invested: number
  portfolio_value: number
  unrealized_gain: number
  unrealized_gain_pct: number | null
  weighted_days_open: number | null
  weight: number | null
  tickers: string[]
}

export interface PortfolioSummaryDTO {
  currency: string
  as_of: string
  invested: number
  portfolio_value: number
  unrealized_gain: number
  unrealized_gain_pct: number | null
  realized_gain: number
  total_gain: number
  holdings: PortfolioHoldingDTO[]
  weighted_days_open: number | null
  simple_tir: number | null
  xirr: number | null
  asset_classes: PortfolioAssetClassDTO[]
  cash: number
  implicit_funding: number
  total_value: number
  /** Every Closed Lot, Sell by Sell in date order, oldest Lot first. */
  closed_lots: PortfolioClosedLotDTO[]
  deposits: number
  withdrawals: number
}

/** A Lot, or part of one, consumed by a Sell; units and prices split-adjusted. */
export interface PortfolioClosedLotDTO {
  sell_transaction_id: number
  ticker: string
  currency: string
  buy_date: string
  sell_date: string
  units: number
  buy_price: number
  sell_price: number
  cost: number
  proceeds: number
  realized_gain: number
  realized_gain_pct: number | null
  days_held: number
}
