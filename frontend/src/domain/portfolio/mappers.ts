import { Decimal } from '../shared/Decimal'
import { parseDateOnly } from '../../utils/dateOnly'
import type {
  PortfolioAssetClassDTO,
  PortfolioClosedLotDTO,
  PortfolioDTO,
  PortfolioHistoryDTO,
  PortfolioHoldingDTO,
  PortfolioLotDTO,
  PortfolioImportResponseDTO,
  PortfolioImportRowResultDTO,
  PortfolioSummaryDTO,
  PortfolioTransactionDTO,
  SessionPricesDTO,
  TransactionSessionResponseDTO,
} from '../../types/portfolio'
import type {
  AssetClassSubtotal,
  ClosedLot,
  Holding,
  ImportResult,
  ImportRowResult,
  Lot,
  Portfolio,
  PortfolioHistory,
  PortfolioSummary,
  PortfolioTransaction,
  SessionPrices,
  TransactionSession,
} from './types'

const decimalOrNull = (value: number | null): Decimal | null =>
  value === null ? null : Decimal.from(value)

export function mapPortfolio(dto: PortfolioDTO): Portfolio {
  return {
    id: dto.id,
    name: dto.name,
    currency: dto.currency,
    createdAt: new Date(dto.created_at),
    updatedAt: new Date(dto.updated_at),
  }
}

export function mapTransaction(dto: PortfolioTransactionDTO): PortfolioTransaction {
  return {
    id: dto.id,
    kind: dto.kind,
    date: parseDateOnly(dto.date),
    ticker: dto.ticker,
    units: decimalOrNull(dto.units),
    price: decimalOrNull(dto.price),
    fees: Decimal.from(dto.fees),
    fxRate: decimalOrNull(dto.fx_rate),
    amount: decimalOrNull(dto.amount),
    note: dto.note,
    session: mapSession(dto.session ?? null),
  }
}

export function mapSession(dto: SessionPricesDTO | null): SessionPrices | null {
  if (dto === null) return null
  return { date: parseDateOnly(dto.date), close: dto.close, low: dto.low, high: dto.high }
}

export function mapTransactionSession(dto: TransactionSessionResponseDTO): TransactionSession {
  return { session: mapSession(dto.session), fxRate: dto.fx_rate }
}

function mapImportRow(dto: PortfolioImportRowResultDTO): ImportRowResult {
  if (dto.status === 'created' && dto.transaction) {
    return { row: dto.row, status: 'created', transaction: mapTransaction(dto.transaction) }
  }
  if (dto.status === 'valid') return { row: dto.row, status: 'valid' }
  return { row: dto.row, status: 'error', error: dto.error ?? 'Not imported' }
}

export function mapImportResult(dto: PortfolioImportResponseDTO): ImportResult {
  return { rows: dto.results.map(mapImportRow), created: dto.created, failed: dto.failed }
}

/** Pivot the columnar wire shape into one row per day. */
export function mapHistory(dto: PortfolioHistoryDTO): PortfolioHistory {
  return {
    currency: dto.currency,
    rows: dto.dates.map((date, i) => ({
      date,
      invested: dto.invested[i],
      portfolioValue: dto.portfolio_value[i],
      cash: dto.cash[i],
      totalValue: dto.total_value[i],
      implicitFunding: dto.implicit_funding[i],
      unrealizedGain: dto.unrealized_gain[i],
      unrealizedGainPct: dto.unrealized_gain_pct[i],
      realizedGain: dto.realized_gain[i],
      totalGain: dto.total_gain[i],
      weightedDaysOpen: dto.weighted_days_open[i],
      performanceIndex: dto.performance_index[i],
      simpleTir: dto.simple_tir[i],
      xirr: dto.xirr[i],
    })),
  }
}

function mapLot(dto: PortfolioLotDTO): Lot {
  return {
    date: parseDateOnly(dto.date),
    units: Decimal.from(dto.units),
    buyPrice: Decimal.from(dto.buy_price),
    cost: Decimal.from(dto.cost),
    value: Decimal.from(dto.value),
    unrealizedGain: Decimal.from(dto.unrealized_gain),
    unrealizedGainPct: dto.unrealized_gain_pct,
    daysOpen: dto.days_open,
    xirr: dto.xirr,
  }
}

function mapHolding(dto: PortfolioHoldingDTO): Holding {
  return {
    ticker: dto.ticker,
    name: dto.name,
    currency: dto.currency,
    units: Decimal.from(dto.units),
    cost: Decimal.from(dto.cost),
    value: Decimal.from(dto.value),
    weight: dto.weight,
    unrealizedGain: Decimal.from(dto.unrealized_gain),
    unrealizedGainPct: dto.unrealized_gain_pct,
    lastPrice: Decimal.from(dto.last_price),
    lastPriceDate: parseDateOnly(dto.last_price_date),
    assetClass: dto.asset_class,
    assetClassOverride: dto.asset_class_override,
    weightedDaysOpen: dto.weighted_days_open,
    xirr: dto.xirr,
    lots: dto.lots.map(mapLot),
    baskets: dto.baskets,
  }
}

function mapAssetClass(dto: PortfolioAssetClassDTO): AssetClassSubtotal {
  return {
    assetClass: dto.asset_class,
    count: dto.count,
    invested: Decimal.from(dto.invested),
    portfolioValue: Decimal.from(dto.portfolio_value),
    unrealizedGain: Decimal.from(dto.unrealized_gain),
    unrealizedGainPct: dto.unrealized_gain_pct,
    weightedDaysOpen: dto.weighted_days_open,
    weight: dto.weight,
    tickers: dto.tickers,
  }
}

function mapClosedLot(dto: PortfolioClosedLotDTO): ClosedLot {
  return {
    sellTransactionId: dto.sell_transaction_id,
    ticker: dto.ticker,
    currency: dto.currency,
    buyDate: parseDateOnly(dto.buy_date),
    sellDate: parseDateOnly(dto.sell_date),
    units: Decimal.from(dto.units),
    buyPrice: Decimal.from(dto.buy_price),
    sellPrice: Decimal.from(dto.sell_price),
    cost: Decimal.from(dto.cost),
    proceeds: Decimal.from(dto.proceeds),
    realizedGain: Decimal.from(dto.realized_gain),
    realizedGainPct: dto.realized_gain_pct,
    daysHeld: dto.days_held,
  }
}

export function mapSummary(dto: PortfolioSummaryDTO): PortfolioSummary {
  return {
    currency: dto.currency,
    asOf: parseDateOnly(dto.as_of),
    invested: Decimal.from(dto.invested),
    portfolioValue: Decimal.from(dto.portfolio_value),
    unrealizedGain: Decimal.from(dto.unrealized_gain),
    unrealizedGainPct: dto.unrealized_gain_pct,
    realizedGain: Decimal.from(dto.realized_gain),
    totalGain: Decimal.from(dto.total_gain),
    holdings: dto.holdings.map(mapHolding),
    weightedDaysOpen: dto.weighted_days_open,
    simpleTir: dto.simple_tir,
    xirr: dto.xirr,
    assetClasses: dto.asset_classes.map(mapAssetClass),
    cash: Decimal.from(dto.cash),
    implicitFunding: Decimal.from(dto.implicit_funding),
    totalValue: Decimal.from(dto.total_value),
    closedLots: dto.closed_lots.map(mapClosedLot),
    deposits: Decimal.from(dto.deposits),
    withdrawals: Decimal.from(dto.withdrawals),
  }
}
