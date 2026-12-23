import { describe, expect, it } from 'vitest'
import { render } from '@testing-library/react'
import { StrategyDraftPanel } from '../StrategyDraftPanel'
import type { UseTradeCreation } from '../../hooks/useTradeCreation'
import type { DraftResult } from '../../domain/strategy/types'
import type { StartingPrice } from '../../domain/ticker/startingPrice'

// The draft says which price its levels are anchored on, and when (#142).
function draft(anchor: StartingPrice): DraftResult {
  return {
    confident: true,
    reason: null,
    breakevenWinRate: 0.4,
    fillRate: 0.8,
    ticker: 'NEW',
    lastBarDate: '2026-12-22',
    referencePrice: anchor.price,
    referencePriceLive: anchor.kind === 'quote',
    anchor,
    speed: 0.01,
    engineLabel: null,
    engineDescription: null,
    presets: [
      {
        kind: 'regular', d2: 10, winRate: 0.6, expectancy: 0.02, expectancyPerDay: 0.002,
        efficiency: 0.001, winRateCi: null, efficiencyCi: null, nTrials: 40,
        entry: 11, stopLoss: 10.5, takeProfit: 12,
      },
    ],
    candidates: [],
  }
}

function renderPanel(result: DraftResult) {
  const form = {
    isAutomatedStrategy: true,
    selectedStrategy: { name: 'HED' },
    draftResult: result,
    draftLoading: false,
    draftError: null,
    plrInput: '1.5',
    draftSide: 'long',
    draftOrderType: 'limit',
    appliedPresetKind: null,
    setPlrInput: () => {},
    setDraftSide: () => {},
    setDraftOrderType: () => {},
    runDraft: () => {},
    applyPreset: () => {},
  } as unknown as UseTradeCreation
  return render(<StrategyDraftPanel form={form} />)
}

describe('StrategyDraftPanel anchor', () => {
  it('says the levels are anchored on the Quote, with its time', () => {
    const asOf = new Date(Date.now() - 10 * 60_000)
    const { container } = renderPanel(draft({ kind: 'quote', price: 11.6, asOf }))

    expect(container).toHaveTextContent(/Levels anchored on the Quote 11\.6 as of \S/)
  })

  it('says the levels are anchored on the Last Close, with its date, for an unpriced ticker', () => {
    const { container } = renderPanel(draft({ kind: 'last_close', price: 11.25, date: '2026-12-22' }))

    expect(container).toHaveTextContent(/Levels anchored on the Last Close 11\.25 close 22 Dec.*no Quote yet/)
  })
})
