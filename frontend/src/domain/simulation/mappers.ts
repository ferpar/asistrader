import type {
  SimulationBaselineReturnDTO,
  SimulationDTO,
  SimulationPerformanceResponse,
  SimulationPortfolioResponse,
  SimulationRevealInstrumentDTO,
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
  RevealScore,
  SimulatedPortfolio,
  Simulation,
  SimulationTransaction,
  TrainingRecord,
} from './types'

export function mapBaselineReturn(dto: SimulationBaselineReturnDTO): BaselineReturn {
  return {
    kind: dto.kind,
    measure: dto.measure,
    applicable: dto.applicable,
    totalReturn: dto.total_return,
    excessReturn: dto.excess_return,
  }
}

export function mapSimulation(dto: SimulationDTO): Simulation {
  return {
    id: dto.id,
    mode: dto.mode,
    status: dto.status,
    player: { apiKeyId: dto.player.api_key_id, name: dto.player.name },
    horizonMonths: dto.horizon_months,
    benchmark: dto.benchmark,
    currency: dto.currency,
    capital: dto.capital,
    fee: dto.fee,
    sessionsElapsed: dto.sessions_elapsed,
    startDate: dto.start_date,
    simulationDate: dto.simulation_date,
    horizonDate: dto.horizon_date,
    reveal: dto.reveal
      ? { totalReturn: dto.reveal.total_return, baselines: dto.reveal.baselines.map(mapBaselineReturn) }
      : null,
  }
}

export function mapPortfolio(dto: SimulationPortfolioResponse): SimulatedPortfolio {
  return {
    sessionsElapsed: dto.sessions_elapsed,
    date: dto.date,
    currency: dto.currency,
    capital: dto.capital,
    cash: dto.cash,
    totalValue: dto.total_value,
    totalReturnPct: dto.total_return_pct,
    performanceIndex: dto.performance_index,
    holdings: dto.holdings.map((h) => ({
      instrument: h.instrument,
      symbol: h.symbol,
      name: h.name,
      units: h.units,
      price: h.price,
      cost: h.cost,
      value: h.value,
      weight: h.weight,
      unrealizedGain: h.unrealized_gain,
      unrealizedGainPct: h.unrealized_gain_pct,
    })),
  }
}

export function mapTransaction(dto: SimulationTransactionDTO): SimulationTransaction {
  return {
    id: dto.id,
    kind: dto.kind,
    session: dto.session,
    date: dto.date,
    instrument: dto.instrument,
    units: dto.units,
    price: dto.price,
    fees: dto.fees,
    amount: dto.amount,
    rationale: dto.rationale,
  }
}

export function mapPerformance(dto: SimulationPerformanceResponse): PerformancePoint[] {
  return dto.points.map((p) => ({
    session: p.session,
    date: p.date,
    performanceIndex: p.performance_index,
    totalValue: p.total_value,
  }))
}

const mapInstrument = (dto: SimulationRevealInstrumentDTO): RevealInstrument => ({
  alias: dto.alias,
  symbol: dto.symbol,
  name: dto.name,
})

const mapScore = (dto: SimulationRevealScoreDTO): RevealScore => ({ totalReturn: dto.total_return, index: dto.index })

export function mapReveal(dto: SimulationRevealResponse): Reveal {
  if (dto.status === 'failed') return { status: 'failed', failure: dto.failure ?? 'Unknown' }
  if (dto.status === 'pending' || !dto.player || !dto.benchmark || !dto.start_date || !dto.end_date) {
    return { status: 'pending' }
  }
  return {
    status: 'ready',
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
  }
}

export function mapTrainingRecord(dto: TrainingRecordResponse): TrainingRecord {
  return {
    players: dto.players.map((p) => ({
      player: { apiKeyId: p.player.api_key_id, name: p.player.name, revoked: p.player.revoked },
      horizons: p.horizons.map((h) => ({
        horizonMonths: h.horizon_months,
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
