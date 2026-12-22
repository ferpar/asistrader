import type {
  ImportResult,
  Portfolio,
  PortfolioHistory,
  PortfolioSummary,
  PortfolioTransaction,
  TransactionInput,
  TransactionSession,
} from './types'

export interface IPortfolioRepository {
  fetchPortfolios(): Promise<Portfolio[]>
  fetchPortfolio(id: number): Promise<Portfolio>
  createPortfolio(name: string, currency?: string): Promise<Portfolio>
  renamePortfolio(id: number, name: string): Promise<Portfolio>
  deletePortfolio(id: number): Promise<void>
  fetchTransactions(portfolioId: number): Promise<PortfolioTransaction[]>
  createTransaction(portfolioId: number, input: TransactionInput): Promise<PortfolioTransaction>
  updateTransaction(
    portfolioId: number,
    transactionId: number,
    input: TransactionInput,
  ): Promise<PortfolioTransaction>
  /** Import Buys and Sells from CSV text; each row is created or reported on its own. */
  importTransactions(portfolioId: number, csv: string): Promise<ImportResult>
  deleteTransaction(portfolioId: number, transactionId: number): Promise<void>
  /** The session of a Buy or Sell of `ticker` on `on` (ISO date), and the stored FX rate. */
  fetchSession(portfolioId: number, ticker: string, on: string): Promise<TransactionSession>
  fetchSummary(portfolioId: number): Promise<PortfolioSummary>
  /** Daily rows from the first Transaction to today, optionally narrowed (ISO dates). */
  fetchHistory(portfolioId: number, range?: { from?: string; to?: string }): Promise<PortfolioHistory>
}
