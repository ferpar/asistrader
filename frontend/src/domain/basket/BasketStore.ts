import { observable } from '@legendapp/state'
import type { BasketChanges, IBasketRepository } from './IBasketRepository'
import type { BenchmarkOverlayStore } from '../benchmark/BenchmarkOverlayStore'
import type { Basket, BasketImportOutcome, BasketImportPreview, BasketStyle, RankingRow } from './types'
import type { IVigorRepository } from '../vigor/IVigorRepository'
import type { Vigor } from '../vigor/types'
import { buildIndexIndicators } from '../radar/indicatorBuild'
import { marketsOf } from './market'
import { startDate } from '../shared/marketDataWindow'
import { detailsOf } from '../ticker/instrumentDetails'

/**
 * The Baskets ranking: every visible Basket measured on its Basket Index, plus
 * every benchmark as a reference row, all through the same indicator builder
 * the radar uses for tickers.
 *
 * Benchmarks are price indices with no adjusted close, so their close stands
 * in for it and they get a Momentum Score too. Note the asymmetry: Basket
 * Indexes are built from dividend-adjusted closes (total return), while a
 * benchmark is a price return (Yahoo has no dividend-adjusted series for
 * indices), so a Basket gets a dividend-yield edge over its benchmark.
 *
 * Benchmark closes come from the shared BenchmarkOverlayStore, so the
 * ranking, the Basket detail page and the Portfolio performance chart share
 * one sync throttle.
 *
 * Each row also carries its Vigor, scored by the backend on the same series
 * (the Basket Index; the benchmark's closes, once synced). A Vigor failure
 * leaves the rows unscored rather than hiding them.
 *
 * `styles$` holds the five Styles a Personal Basket may be given, loaded
 * with the ranking; a failure there keeps the ones already loaded.
 */
export class BasketStore {
  readonly baskets$ = observable<Basket[]>([])
  readonly rows$ = observable<RankingRow[]>([])
  readonly styles$ = observable<BasketStyle[]>([])
  readonly loading$ = observable(false)
  readonly error$ = observable<string | null>(null)

  constructor(
    private readonly basketRepo: IBasketRepository,
    private readonly benchmarks: BenchmarkOverlayStore,
    private readonly vigor: IVigorRepository,
  ) {}

  async loadRanking(): Promise<void> {
    this.loading$.set(true)
    this.error$.set(null)
    const start = startDate()
    try {
      const [baskets, indexes, benchmarkRows, basketVigor, styles] = await Promise.all([
        this.basketRepo.fetchBaskets(),
        this.basketRepo.fetchBasketIndexes(start),
        this.loadBenchmarkRows(start),
        this.vigor.fetchBasketVigor().catch((): Record<number, Vigor> => ({})),
        this.basketRepo.fetchStyles().catch(() => this.styles$.peek()),
      ])
      const basketRows: RankingRow[] = baskets.map((b) => ({
        kind: b.kind,
        id: b.id,
        name: b.name,
        memberCount: b.members.length,
        markets: marketsOf(b.members.map((m) => b.memberMarkets[m])),
        indicators: buildIndexIndicators(`basket:${b.id}`, indexes.data[b.id] ?? [], indexes.errors[b.id] ?? null),
        description: b.description,
        style: b.style,
        vigor: basketVigor[b.id],
      }))
      this.baskets$.set(baskets)
      this.styles$.set(styles)
      this.rows$.set([...basketRows, ...benchmarkRows])
    } catch (err) {
      this.error$.set(err instanceof Error ? err.message : 'Failed to load baskets')
    } finally {
      this.loading$.set(false)
    }
  }

  /** Benchmark reference rows; a benchmark failure never hides the Baskets. */
  private async loadBenchmarkRows(start: string): Promise<RankingRow[]> {
    await this.benchmarks.load(start)
    const series = this.benchmarks.series$.peek()
    const errors = this.benchmarks.errors$.peek()
    const benchmarks = this.benchmarks.benchmarks$.peek()
    const vigor = await this.vigor
      .fetchVigor(benchmarks.map((b) => b.symbol))
      .catch((): Record<string, Vigor> => ({}))
    return benchmarks.map((b) => ({
      kind: 'benchmark' as const,
      id: b.symbol,
      name: b.name ?? b.symbol,
      memberCount: null,
      markets: marketsOf([b.listingCountry]),
      indicators: buildIndexIndicators(b.symbol, series[b.symbol] ?? [], errors[b.symbol] ?? null),
      details: detailsOf(b),
      vigor: vigor[b.symbol.toUpperCase()],
    }))
  }

  // --- Personal Basket writes ---------------------------------------------
  //
  // Each write updates `baskets$` (and drops or renames ranking rows) right
  // away; callers reload the ranking when they're done, since new Baskets
  // and member changes move the indexes.

  async createBasket(name: string): Promise<Basket> {
    const basket = await this.basketRepo.createBasket(name)
    this.baskets$.set([...this.baskets$.peek(), basket])
    return basket
  }

  /** Rename a Personal Basket, or set or clear its Style. */
  async updateBasket(id: number, changes: BasketChanges): Promise<Basket> {
    const basket = await this.basketRepo.updateBasket(id, changes)
    this.replace(basket)
    this.rows$.set(
      this.rows$
        .peek()
        .map((r) => (r.kind !== 'benchmark' && r.id === id ? { ...r, name: basket.name, style: basket.style } : r)),
    )
    return basket
  }

  async deleteBasket(id: number): Promise<void> {
    await this.basketRepo.deleteBasket(id)
    this.baskets$.set(this.baskets$.peek().filter((b) => b.id !== id))
    this.rows$.set(this.rows$.peek().filter((r) => r.kind === 'benchmark' || r.id !== id))
  }

  async copyBasket(id: number, name?: string): Promise<Basket> {
    const basket = await this.basketRepo.copyBasket(id, name)
    this.baskets$.set([...this.baskets$.peek(), basket])
    return basket
  }

  async addMember(id: number, symbol: string): Promise<Basket> {
    const basket = await this.basketRepo.addMember(id, symbol)
    this.replace(basket)
    return basket
  }

  async removeMember(id: number, symbol: string): Promise<void> {
    await this.basketRepo.removeMember(id, symbol)
    const basket = this.baskets$.peek().find((b) => b.id === id)
    if (basket) this.replace({ ...basket, members: basket.members.filter((m) => m !== symbol) })
  }

  /** What importing the text would do, into Basket `basketId` or a new one. Writes nothing. */
  previewImport(text: string, basketId?: number): Promise<BasketImportPreview> {
    return this.basketRepo.previewImport(text, basketId)
  }

  /** Import the text into a Personal Basket, all or nothing. */
  async importInto(id: number, text: string): Promise<BasketImportOutcome> {
    const outcome = await this.basketRepo.importInto(id, text)
    if (outcome.basket) this.replace(outcome.basket)
    return outcome
  }

  /** Create a Personal Basket from the text's instruments, all or nothing. */
  async importAsNewBasket(name: string, description: string | null, text: string): Promise<BasketImportOutcome> {
    const outcome = await this.basketRepo.importAsNewBasket(name, description, text)
    if (outcome.basket) this.baskets$.set([...this.baskets$.peek(), outcome.basket])
    return outcome
  }

  /**
   * Make sure `basket` is in `baskets$`, e.g. one opened straight from its
   * detail page before the ranking ever loaded, so member edits can track it.
   */
  remember(basket: Basket): void {
    if (this.baskets$.peek().some((b) => b.id === basket.id)) return
    this.baskets$.set([...this.baskets$.peek(), basket])
  }

  private replace(basket: Basket): void {
    this.baskets$.set(this.baskets$.peek().map((b) => (b.id === basket.id ? basket : b)))
  }
}
