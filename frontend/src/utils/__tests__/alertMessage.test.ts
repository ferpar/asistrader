import { describe, it, expect } from 'vitest'
import { buildAlertMessage, describeSplitRatio } from '../alertMessage'
import { Decimal } from '../../domain/shared/Decimal'
import type { EntryAlert, SLTPAlert, LayeredAlert, SplitAlert } from '../../domain/trade/types'

const entry = (over: Partial<EntryAlert> = {}): EntryAlert => ({
  tradeId: 1,
  ticker: 'AAPL',
  hitType: 'entry',
  hitDate: '2025-01-15',
  entryPrice: Decimal.from(150),
  autoDetect: false,
  autoOpened: false,
  currency: 'USD',
  priceHint: 2,
  alertKind: 'entry',
  levelKey: 'entry',
  dismissed: false,
  hitKind: 'intraday',
  barOpen: null,
  prevClose: null,
  ...over,
})

const sltp = (over: Partial<SLTPAlert> = {}): SLTPAlert => ({
  tradeId: 2,
  ticker: 'MSFT',
  hitType: 'sl',
  hitDate: '2025-01-15',
  hitPrice: Decimal.from(140),
  autoDetect: false,
  autoClosed: false,
  currency: 'USD',
  priceHint: 2,
  alertKind: 'sltp',
  levelKey: 'sl',
  dismissed: false,
  hitKind: 'intraday',
  barOpen: null,
  prevClose: null,
  alsoWouldHaveHit: [],
  ...over,
})

const layered = (over: Partial<LayeredAlert> = {}): LayeredAlert => ({
  tradeId: 3,
  ticker: 'VOD.L',
  levelType: 'tp',
  levelIndex: 1,
  hitDate: '2025-01-15',
  hitPrice: Decimal.from(95),
  unitsClosed: 50,
  remainingUnits: 50,
  autoDetect: false,
  autoProcessed: false,
  currency: 'GBp',
  priceHint: 2,
  alertKind: 'layered',
  levelKey: 'tp:1',
  dismissed: false,
  hitKind: 'intraday',
  barOpen: null,
  prevClose: null,
  alsoWouldHaveHit: [],
  ...over,
})

describe('buildAlertMessage', () => {
  describe('entry alerts', () => {
    it('omits price when auto-opened', () => {
      expect(buildAlertMessage(entry({ autoOpened: true }))).toBe(
        'AAPL: Entry hit on 2025-01-15. Trade auto-opened.',
      )
    })

    it('shows the entry price for manual review', () => {
      expect(buildAlertMessage(entry())).toBe(
        'AAPL: Entry hit on 2025-01-15 at $150.00. Review to open.',
      )
    })
  })

  describe('sltp alerts', () => {
    it('labels stop-loss hits', () => {
      expect(buildAlertMessage(sltp())).toBe(
        'MSFT: Stop Loss hit on 2025-01-15 at $140.00. Consider closing manually.',
      )
    })

    it('labels take-profit hits', () => {
      expect(buildAlertMessage(sltp({ hitType: 'tp' }))).toContain('Take Profit hit')
    })

    it('reports auto-closed trades', () => {
      expect(buildAlertMessage(sltp({ autoClosed: true }))).toBe(
        'MSFT: Stop Loss hit on 2025-01-15. Trade auto-closed at $140.00.',
      )
    })

    it('flags same-day SL/TP conflicts without a price', () => {
      expect(buildAlertMessage(sltp({ hitType: 'both' }))).toBe(
        'MSFT: Both SL and TP hit on 2025-01-15. Manual resolution required.',
      )
    })
  })

  describe('layered alerts', () => {
    it('reports a partial close with units and price', () => {
      expect(buildAlertMessage(layered())).toBe(
        'VOD.L: Take Profit 1 hit on 2025-01-15. Closed 50 units at 95.00 GBp.',
      )
    })

    it('reports a full close when no units remain', () => {
      expect(buildAlertMessage(layered({ remainingUnits: 0 }))).toBe(
        'VOD.L: Take Profit 1 hit on 2025-01-15. Trade fully closed.',
      )
    })
  })

  describe('hit kind suffixes', () => {
    it('gap fills include the open and prev close prices', () => {
      const msg = buildAlertMessage(
        sltp({ hitKind: 'gap', hitPrice: Decimal.from(98), barOpen: Decimal.from(98), prevClose: Decimal.from(100) }),
      )
      expect(msg).toContain('(gap from $100.00 to $98.00)')
    })

    it('gap-on-entry hits are flagged with the open price', () => {
      const msg = buildAlertMessage(
        sltp({ hitKind: 'gap_on_entry', hitPrice: Decimal.from(90), barOpen: Decimal.from(90), prevClose: null }),
      )
      expect(msg).toContain('(gap on entry day, open $90.00)')
    })

    it('unverifiable hits say so explicitly', () => {
      const msg = buildAlertMessage(sltp({ hitKind: 'unverifiable' }))
      expect(msg).toContain('unverifiable')
    })

    it('lists also-would-have-hit when the loser was annotated', () => {
      const msg = buildAlertMessage(sltp({ alsoWouldHaveHit: ['tp'] }))
      expect(msg).toContain('TP would have also hit')
    })
  })

  describe('currency formatting', () => {
    it('formats prices in the ticker currency, not always dollars', () => {
      const jpy = buildAlertMessage(
        sltp({ ticker: '7203.T', currency: 'JPY', priceHint: 0, hitPrice: Decimal.from(2500) }),
      )
      expect(jpy).toContain('¥2,500')
      expect(jpy).not.toContain('$')
    })

    it('renders GBp pence with the GBp suffix', () => {
      expect(buildAlertMessage(layered())).toContain('95.00 GBp')
    })
  })
})

describe('split notices (ADR 0009)', () => {
  const split = (over: Partial<SplitAlert> = {}): SplitAlert => ({
    tradeId: 641,
    ticker: 'SNDK',
    hitDate: '2026-11-20',
    ratio: 8,
    spinOff: false,
    outcome: 'adjusted',
    unitsBefore: 1,
    unitsAfter: 8,
    entryBefore: Decimal.from(1716.8),
    entryAfter: Decimal.from(214.6),
    levels: [
      { levelType: 'sl', orderIndex: 1, priceBefore: Decimal.from(610.27), priceAfter: Decimal.from(76.28) },
    ],
    cashUnits: null,
    cashPrice: null,
    exitPrice: null,
    currency: 'USD',
    priceHint: 2,
    alertKind: 'split',
    levelKey: 'split',
    dismissed: false,
    ...over,
  })

  it('tells what the Split changed and to check the broker', () => {
    expect(buildAlertMessage(split())).toBe(
      'SNDK split 8-for-1 on 2026-11-20: 1 → 8 units, entry $1,716.80 → $214.60, SL $610.27 → $76.28. '
        + "Check your broker's orders: many brokers cancel open orders on a split.",
    )
  })

  it('names a spin-off and the cash paid for a fraction', () => {
    const message = buildAlertMessage(split({
      ticker: 'SPGI', ratio: 1.057, spinOff: true, unitsBefore: 6, unitsAfter: 6, levels: [],
      entryBefore: Decimal.from(416.89), entryAfter: Decimal.from(394.41),
      cashUnits: 0.342, cashPrice: Decimal.from(400),
    }))
    expect(message).toContain('SPGI spin-off on 2026-11-20 (ratio 1.057)')
    expect(message).toContain('0.342 units paid out in cash at $400.00.')
  })

  it('says when the cash for a fraction is still owed', () => {
    const message = buildAlertMessage(split({
      ticker: 'SPGI', ratio: 1.057, spinOff: true, unitsBefore: 6, unitsAfter: 6, levels: [],
      cashUnits: 0.342, cashPrice: null,
    }))
    expect(message).toContain('0.342 units to be paid out in cash at the first close on or after it.')
  })

  it('tells a Trade left as it was, closed or canceled', () => {
    expect(buildAlertMessage(split({ outcome: 'already_new' }))).toBe(
      'SNDK split 8-for-1 on 2026-11-20: this Trade was already in the new basis, nothing changed.',
    )
    expect(buildAlertMessage(split({ outcome: 'closed', ratio: 0.04, unitsBefore: 15, exitPrice: Decimal.from(2.2) }))).toBe(
      'SNDK split 1-for-25 on 2026-11-20 left no whole unit: Trade closed, 15 units paid out at $2.20 each.',
    )
    expect(buildAlertMessage(split({ outcome: 'canceled' }))).toContain('left no whole unit: Trade canceled.')
  })

  it('describes ratios as brokers do', () => {
    expect([2, 1.5, 0.04, 0.1, 25].map(describeSplitRatio)).toEqual(['2-for-1', '3-for-2', '1-for-25', '1-for-10', '25-for-1'])
  })
})
