import { describe, it, expect } from 'vitest'
import { Decimal } from '../../shared/Decimal'
import { mapTrade, mapExitLevel, mapPriceData, mapEntryAlert, mapSLTPAlert, mapLayeredAlert, mapSplitAlert, mapDetectionResponse } from '../mappers'
import type { Trade, ExitLevel, PriceData, EntryAlert, SLTPAlert, LayeredAlert, SplitAlertDTO, TradeDetectionResponse } from '../../../types/trade'

describe('mapExitLevel', () => {
  it('maps all fields correctly', () => {
    const dto: ExitLevel = {
      id: 1,
      trade_id: 10,
      level_type: 'tp',
      price: 170,
      units_pct: 0.5,
      order_index: 1,
      status: 'hit',
      hit_date: '2025-01-17',
      units_closed: 5,
      move_sl_to_breakeven: true,
    }

    const result = mapExitLevel(dto)

    expect(result.id).toBe(1)
    expect(result.tradeId).toBe(10)
    expect(result.levelType).toBe('tp')
    expect(result.price).toBeInstanceOf(Decimal)
    expect(result.price.toNumber()).toBe(170)
    expect(result.unitsPct).toBeInstanceOf(Decimal)
    expect(result.unitsPct.toNumber()).toBe(0.5)
    expect(result.orderIndex).toBe(1)
    expect(result.status).toBe('hit')
    expect(result.hitDate).toBeInstanceOf(Date)
    expect(result.unitsClosed).toBe(5)
    expect(result.moveSlToBreakeven).toBe(true)
  })

  it('maps null hit_date to null', () => {
    const dto: ExitLevel = {
      id: 2,
      trade_id: 10,
      level_type: 'sl',
      price: 140,
      units_pct: 1.0,
      order_index: 1,
      status: 'pending',
      hit_date: null,
      units_closed: null,
      move_sl_to_breakeven: false,
    }

    const result = mapExitLevel(dto)

    expect(result.hitDate).toBeNull()
    expect(result.unitsClosed).toBeNull()
  })
})

describe('mapTrade', () => {
  const dto: Trade = {
    id: 1,
    number: 1,
    ticker: 'AAPL',
    ticker_name: 'Apple Inc.',
    ticker_currency: 'USD',
    ticker_price_hint: 2,
    status: 'open',
    amount: 1500,
    units: 10,
    entry_price: 150,
    stop_loss: 140,
    take_profit: 170,
    date_planned: '2025-01-10',
    date_ordered: '2025-01-10',
    date_actual: '2025-01-11',
    exit_date: null,
    exit_type: null,
    exit_price: null,
    order_type: null,
    time_in_effect: null,
    gtd_date: null,
    auto_detect: false,
    is_layered: false,
    remaining_units: null,
    exit_levels: [],
    strategy_id: 1,
    strategy_name: 'Swing',
    followed_faithfully: null,
    strategy_snapshot: null,
    cancel_reason: null,
    risk_abs: -100,
    profit_abs: 200,
    risk_pct: -0.0667,
    profit_pct: 0.1333,
    ratio: 2.0,
  }

  it('maps trade fields to camelCase with Decimal', () => {
    const result = mapTrade(dto)

    expect(result.id).toBe(1)
    expect(result.number).toBe(1)
    expect(result.ticker).toBe('AAPL')
    expect(result.status).toBe('open')
    expect(result.amount).toBeInstanceOf(Decimal)
    expect(result.amount.toNumber()).toBe(1500)
    expect(result.units).toBe(10)
    expect(result.entryPrice.toNumber()).toBe(150)
    expect(result.stopLoss.toNumber()).toBe(140)
    expect(result.takeProfit.toNumber()).toBe(170)
    expect(result.autoDetect).toBe(false)
    expect(result.isLayered).toBe(false)
    expect(result.strategyId).toBe(1)
    expect(result.strategyName).toBe('Swing')
  })

  it('maps dates as Date objects', () => {
    const result = mapTrade(dto)

    expect(result.datePlanned).toBeInstanceOf(Date)
    expect(result.dateOrdered).toBeInstanceOf(Date)
    expect(result.dateActual).toBeInstanceOf(Date)
    expect(result.exitDate).toBeNull()
  })

  it('maps null date_ordered to null', () => {
    const result = mapTrade({ ...dto, date_ordered: null })
    expect(result.dateOrdered).toBeNull()
  })

  it('maps metrics as Decimal', () => {
    const result = mapTrade(dto)

    expect(result.riskAbs).toBeInstanceOf(Decimal)
    expect(result.riskAbs.toNumber()).toBe(-100)
    expect(result.profitAbs.toNumber()).toBe(200)
    expect(result.riskPct.toNumber()).toBe(-0.0667)
    expect(result.profitPct.toNumber()).toBe(0.1333)
    expect(result.ratio.toNumber()).toBe(2.0)
  })

  it('maps null exitPrice to null', () => {
    const result = mapTrade(dto)
    expect(result.exitPrice).toBeNull()
  })

  it('maps non-null exitPrice to Decimal', () => {
    const result = mapTrade({ ...dto, exit_price: 165 })
    expect(result.exitPrice).toBeInstanceOf(Decimal)
    expect(result.exitPrice!.toNumber()).toBe(165)
  })

  it('maps exit_levels', () => {
    const tradeWithLevels: Trade = {
      ...dto,
      is_layered: true,
      exit_levels: [{
        id: 1,
        trade_id: 1,
        level_type: 'tp',
        price: 170,
        units_pct: 1.0,
        order_index: 1,
        status: 'pending',
        hit_date: null,
        units_closed: null,
        move_sl_to_breakeven: false,
      }],
    }

    const result = mapTrade(tradeWithLevels)
    expect(result.exitLevels).toHaveLength(1)
    expect(result.exitLevels[0].price).toBeInstanceOf(Decimal)
  })
})

describe('mapPriceData', () => {
  it('maps valid price', () => {
    const dto: PriceData = { price: 155, currency: 'USD', valid: true }
    const result = mapPriceData(dto)

    expect(result.price).toBeInstanceOf(Decimal)
    expect(result.price!.toNumber()).toBe(155)
    expect(result.currency).toBe('USD')
    expect(result.valid).toBe(true)
  })

  it('maps null price', () => {
    const dto: PriceData = { price: null, currency: null, valid: false }
    const result = mapPriceData(dto)

    expect(result.price).toBeNull()
    expect(result.currency).toBeNull()
    expect(result.valid).toBe(false)
    expect(result.asOf).toBeNull()
  })

  it('maps when the Quote was taken', () => {
    const dto: PriceData = { price: 155, currency: 'USD', valid: true, as_of: '2026-12-14T09:50:03Z' }

    expect(mapPriceData(dto).asOf?.toISOString()).toBe('2026-12-14T09:50:03.000Z')
  })

  it('leaves the time unknown when the backend doesn’t send one', () => {
    const dto: PriceData = { price: 155, currency: 'USD', valid: true }

    expect(mapPriceData(dto).asOf).toBeNull()
  })
})

describe('mapEntryAlert', () => {
  it('maps all fields', () => {
    const dto: EntryAlert = {
      trade_id: 1,
      ticker: 'AAPL',
      hit_type: 'entry',
      hit_date: '2025-01-15',
      entry_price: 150,
      auto_detect: true,
      auto_opened: true,
      currency: 'GBP',
      price_hint: 2,
      alert_kind: 'entry',
      level_key: 'entry',
      dismissed: false,
      hit_kind: 'intraday',
      bar_open: null,
      prev_close: null,
    }

    const result = mapEntryAlert(dto)

    expect(result.tradeId).toBe(1)
    expect(result.ticker).toBe('AAPL')
    expect(result.hitType).toBe('entry')
    expect(result.hitDate).toBe('2025-01-15')
    expect(result.entryPrice).toBeInstanceOf(Decimal)
    expect(result.entryPrice.toNumber()).toBe(150)
    expect(result.autoDetect).toBe(true)
    expect(result.autoOpened).toBe(true)
    expect(result.currency).toBe('GBP')
    expect(result.priceHint).toBe(2)
    expect(result.alertKind).toBe('entry')
    expect(result.levelKey).toBe('entry')
    expect(result.dismissed).toBe(false)
  })
})

describe('mapSLTPAlert', () => {
  it('maps all fields', () => {
    const dto: SLTPAlert = {
      trade_id: 2,
      ticker: 'MSFT',
      hit_type: 'sl',
      hit_date: '2025-01-15',
      hit_price: 140,
      auto_detect: true,
      auto_closed: true,
      currency: 'JPY',
      price_hint: 0,
      alert_kind: 'sltp',
      level_key: 'sl',
      dismissed: true,
      hit_kind: 'intraday',
      bar_open: null,
      prev_close: null,
      also_would_have_hit: [],
    }

    const result = mapSLTPAlert(dto)

    expect(result.tradeId).toBe(2)
    expect(result.hitPrice).toBeInstanceOf(Decimal)
    expect(result.hitPrice.toNumber()).toBe(140)
    expect(result.autoClosed).toBe(true)
    expect(result.currency).toBe('JPY')
    expect(result.priceHint).toBe(0)
    expect(result.alertKind).toBe('sltp')
    expect(result.levelKey).toBe('sl')
    expect(result.dismissed).toBe(true)
  })
})

describe('mapLayeredAlert', () => {
  it('maps all fields', () => {
    const dto: LayeredAlert = {
      trade_id: 3,
      ticker: 'GOOG',
      level_type: 'tp',
      level_index: 1,
      hit_date: '2025-01-15',
      hit_price: 180,
      units_closed: 5,
      remaining_units: 10,
      auto_detect: false,
      auto_processed: true,
      currency: 'GBp',
      price_hint: 2,
      alert_kind: 'layered',
      level_key: 'tp:1',
      dismissed: false,
      hit_kind: 'intraday',
      bar_open: null,
      prev_close: null,
      also_would_have_hit: [],
    }

    const result = mapLayeredAlert(dto)

    expect(result.tradeId).toBe(3)
    expect(result.levelType).toBe('tp')
    expect(result.levelIndex).toBe(1)
    expect(result.hitPrice).toBeInstanceOf(Decimal)
    expect(result.unitsClosed).toBe(5)
    expect(result.remainingUnits).toBe(10)
    expect(result.autoProcessed).toBe(true)
    expect(result.currency).toBe('GBp')
    expect(result.priceHint).toBe(2)
    expect(result.alertKind).toBe('layered')
    expect(result.levelKey).toBe('tp:1')
    expect(result.dismissed).toBe(false)
  })
})

describe('mapDetectionResponse', () => {
  it('maps full detection response', () => {
    const dto: TradeDetectionResponse = {
      entry_alerts: [{
        trade_id: 1,
        ticker: 'AAPL',
        hit_type: 'entry',
        hit_date: '2025-01-15',
        entry_price: 150,
        auto_detect: true,
        auto_opened: true,
        currency: 'USD',
        price_hint: 2,
        alert_kind: 'entry',
        level_key: 'entry',
        dismissed: false,
        hit_kind: 'intraday',
        bar_open: null,
        prev_close: null,
      }],
      sltp_alerts: [{
        trade_id: 2,
        ticker: 'MSFT',
        hit_type: 'sl',
        hit_date: '2025-01-15',
        hit_price: 140,
        auto_detect: true,
        auto_closed: true,
        currency: 'USD',
        price_hint: 2,
        alert_kind: 'sltp',
        level_key: 'sl',
        dismissed: false,
        hit_kind: 'intraday',
        bar_open: null,
        prev_close: null,
        also_would_have_hit: [],
      }],
      layered_alerts: [],
      auto_opened_count: 1,
      auto_closed_count: 1,
      partial_close_count: 0,
      conflict_count: 2,
    }

    const result = mapDetectionResponse(dto)

    expect(result.entryAlerts).toHaveLength(1)
    expect(result.entryAlerts[0].tradeId).toBe(1)
    expect(result.sltpAlerts).toHaveLength(1)
    expect(result.sltpAlerts[0].tradeId).toBe(2)
    expect(result.layeredAlerts).toHaveLength(0)
    expect(result.result.autoOpenedCount).toBe(1)
    expect(result.result.autoClosedCount).toBe(1)
    expect(result.result.partialCloseCount).toBe(0)
    expect(result.result.conflictCount).toBe(2)
  })
})

describe('mapSplitAlert', () => {
  it('maps a Split Adjustment notice, prices as Decimals', () => {
    const dto: SplitAlertDTO = {
      trade_id: 641, ticker: 'SNDK', hit_date: '2026-11-20', ratio: 8, spin_off: false, outcome: 'adjusted',
      units_before: 1, units_after: 8, entry_before: 1716.8, entry_after: 214.6,
      levels: [{ level_type: 'sl', order_index: 1, price_before: 610.27, price_after: 76.28 }],
      cash_units: null, cash_price: null, exit_price: null, currency: 'USD', price_hint: 2,
      alert_kind: 'split', level_key: 'split', dismissed: false,
    }

    const alert = mapSplitAlert(dto)

    expect(alert.entryAfter?.toNumber()).toBe(214.6)
    expect(alert.levels[0].priceAfter.toNumber()).toBe(76.28)
    expect(alert.cashPrice).toBeNull()
    expect(alert.levelKey).toBe('split')
  })

  it('reads a detection response without split notices as none', () => {
    const { splitAlerts, result } = mapDetectionResponse({
      entry_alerts: [], sltp_alerts: [], layered_alerts: [],
      auto_opened_count: 0, auto_closed_count: 0, partial_close_count: 0, conflict_count: 0,
    })
    expect(splitAlerts).toEqual([])
    expect(result.splitAdjustedCount).toBe(0)
  })
})
