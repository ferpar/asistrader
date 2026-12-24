import { Decimal } from '../shared/Decimal'
import type {
  SimulationBaselineReturnDTO,
  SimulationOrderDTO,
  SimulationDTO,
  SimulationPlayerDTO,
  SimulationPerformanceResponse,
  SimulationPortfolioResponse,
  SimulationRevealInstrumentDTO,
  SimulationRevealOrderDTO,
  SimulationRevealResponse,
  SimulationRevealScoreDTO,
  SimulationTransactionDTO,
  TrainingRecordResponse,
} from '../../types/simulation'
import type {
  BaselineReturn,
  PerformancePoint,
  Reveal,
  RevealInstrument,
  RevealOrder,
  RevealScore,
  SimulatedPortfolio,
  Simulation,
  SimulationPlayer,
  SimulationOrder,
  SimulationTransaction,
  TrainingRecord,
} from './types'

const decimalOrNull = (value: number | null): Decimal | null => (value === null ? null : Decimal.from(value))

export function mapBaselineReturn(dto: SimulationBaselineReturnDTO): BaselineReturn {
  return {
    kind: dto.kind,
    measure: dto.measure,
    applicable: dto.applicable,
    totalReturn: dto.total_return,
    excessReturn: dto.excess_return,
  }
}

export function mapPlayer(dto: SimulationPlayerDTO): SimulationPlayer {
  return { kind: dto.kind, apiKeyId: dto.api_key_id, selectionRuleId: dto.selection_rule_id, name: dto.name }
}

export function mapSimulation(dto: SimulationDTO): Simulation {
  return {
    id: dto.id,
    mode: dto.mode,
    status: dto.status,
    player: mapPlayer(dto.player),
    horizonMonths: dto.horizon_months,
    benchmark: dto.benchmark,
    currency: dto.currency,
    capital: Decimal.from(dto.capital),
    fee: dto.fee,
    sessionsElapsed: dto.sessions_elapsed,
    startDate: dto.start_date,
    simulationDate: dto.simulation_date,
    horizonDate: dto.horizon_date,
    reveal: dto.reveal
      ? { totalReturn: dto.reveal.total_return, baselines: dto.reveal.baselines.map(mapBaselineReturn) }
      : null,
    backtest: dto.backtest
      ? {
          presetName: dto.backtest.preset_name,
          topN: dto.backtest.top_n,
          rebalanceSessions: dto.backtest.rebalance_sessions,
        }
      : null,
  }
}

export function mapOrder(dto: SimulationOrderDTO): SimulationOrder {
  return {
    id: dto.id,
    side: dto.side,
    instrument: dto.instrument,
    amount: decimalOrNull(dto.amount),
    units: decimalOrNull(dto.units),
    fraction: dto.fraction,
    rationale: dto.rationale,
    status: dto.status,
    placedSession: dto.placed_session,
    placedDate: dto.placed_date,
    note: dto.note,
  }
}

export function mapPortfolio(dto: SimulationPortfolioResponse): SimulatedPortfolio {
  return {
    sessionsElapsed: dto.sessions_elapsed,
    date: dto.date,
    currency: dto.currency,
    capital: Decimal.from(dto.capital),
    cash: Decimal.from(dto.cash),
    availableCash: Decimal.from(dto.available_cash),
    totalValue: Decimal.from(dto.total_value),
    totalReturnPct: dto.total_return_pct,
    performanceIndex: dto.performance_index,
    holdings: dto.holdings.map((h) => ({
      instrument: h.instrument,
      symbol: h.symbol,
      name: h.name,
      units: decimalOrNull(h.units),
      price: decimalOrNull(h.price),
      cost: Decimal.from(h.cost),
      value: Decimal.from(h.value),
      weight: h.weight,
      unrealizedGain: Decimal.from(h.unrealized_gain),
      unrealizedGainPct: h.unrealized_gain_pct,
    })),
    pendingOrders: dto.pending_orders.map(mapOrder),
  }
}

export function mapTransaction(dto: SimulationTransactionDTO): SimulationTransaction {
  return {
    id: dto.id,
    kind: dto.kind,
    session: dto.session,
    date: dto.date,
    instrument: dto.instrument,
    units: decimalOrNull(dto.units),
    price: decimalOrNull(dto.price),
    fees: decimalOrNull(dto.fees),
    amount: Decimal.from(dto.amount),
    rationale: dto.rationale,
  }
}

export function mapPerformance(dto: SimulationPerformanceResponse): PerformancePoint[] {
  return dto.points.map((p) => ({
    session: p.session,
    date: p.date,
    performanceIndex: p.performance_index,
    totalValue: Decimal.from(p.total_value),
  }))
}

const mapInstrument = (dto: SimulationRevealInstrumentDTO): RevealInstrument => ({
  alias: dto.alias,
  symbol: dto.symbol,
  name: dto.name,
})

const mapRevealOrder = (dto: SimulationRevealOrderDTO): RevealOrder => ({
  id: dto.id,
  side: dto.side,
  status: dto.status,
  instrument: mapInstrument(dto.instrument),
  placedSession: dto.placed_session,
  placedDate: dto.placed_date,
  filledDate: dto.filled_date,
  amount: decimalOrNull(dto.amount),
  units: decimalOrNull(dto.units),
  price: decimalOrNull(dto.price),
  total: decimalOrNull(dto.total),
  rationale: dto.rationale,
  note: dto.note,
})

const mapScore = (dto: SimulationRevealScoreDTO): RevealScore => ({ totalReturn: dto.total_return, index: dto.index })

export function mapReveal(dto: SimulationRevealResponse): Reveal {
  if (dto.status === 'failed') return { status: 'failed', failure: dto.failure ?? 'Unknown' }
  if (dto.status === 'pending' || !dto.player || !dto.benchmark || !dto.start_date || !dto.end_date) {
    return { status: 'pending' }
  }
  return {
    status: 'ready',
    currency: dto.currency,
    statements: dto.statements,
    methodVersion: dto.method_version,
    instrumentsBought: dto.instruments_bought,
    startDate: dto.start_date,
    endDate: dto.end_date,
    benchmark: mapInstrument(dto.benchmark),
    sessions: dto.sessions.map((s) => ({ session: s.session, date: s.date })),
    player: mapScore(dto.player),
    baselines: dto.baselines.map((b) => ({
      kind: b.kind,
      measure: b.measure,
      applicable: b.applicable,
      score: b.score ? mapScore(b.score) : null,
      excessReturn: b.excess_return,
    })),
    instruments: dto.instruments.map(mapInstrument),
    orders: dto.orders.map(mapRevealOrder),
  }
}

export function mapTrainingRecord(dto: TrainingRecordResponse): TrainingRecord {
  return {
    players: dto.players.map((p) => ({
      player: { ...mapPlayer(p.player), revoked: p.player.revoked, deleted: p.player.deleted },
      horizons: p.horizons.map((h) => ({
        horizonMonths: h.horizon_months,
        methodVersion: h.method_version,
        reveals: h.reveals,
        failed: h.failed,
        averageTotalReturn: h.average_total_return,
        baselines: h.baselines.map((b) => ({
          kind: b.kind,
          measure: b.measure,
          scored: b.scored,
          averageExcessReturn: b.average_excess_return,
          beaten: b.beaten,
          beatRate: b.beat_rate,
        })),
        simulations: h.simulations.map((s) => ({
          simulationId: s.simulation_id,
          mode: s.mode,
          status: s.status,
          totalReturn: s.total_return,
          baselines: s.baselines.map(mapBaselineReturn),
          failure: s.failure,
        })),
      })),
    })),
  }
}
