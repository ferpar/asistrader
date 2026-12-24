/**
 * What the Preset parity fixture records: the rows the Radar shows under a
 * Preset on a past date, in its order, for a universe of cards. The backend's
 * simulation engine must return the same rows
 * (`backend/src/asistrader/simulation/engine/presets.py`).
 *
 * On a past date there are no Trades, so a Preset's trade-related settings
 * are ignored: the activity filter, the trade filters, the flat view and the
 * trade sort keys. A trade sort key falls back to the default sort, which is
 * the order the Radar gives it without Trades (`../__tests__/presetParity.test.ts`
 * checks that).
 *
 * The fixture (`../__fixtures__/presetParity.json`) is written from these by
 * `frontend/scripts/generateVigorParity.ts`, and checked by
 * `../__tests__/presetParity.test.ts` here and by
 * `backend/tests/test_simulation/test_preset_parity.py` against the engine.
 */
import { applyGroupedView, mergeWithDefault, withoutTrades } from '../filterSort'
import type { TickerIndicators } from '../types'
import { cardIndicators, type CardParityInput } from './cardParity'

export { CARD_SORT_KEYS } from '../filterSort'

export interface PresetParityCard {
  input: CardParityInput
  /** The instrument's name, which the search matches too. */
  name: string | null
}

export interface PresetParityCase {
  name: string
  /** A stored Preset config, as saved: anything, ideally a sparse diff from the defaults. */
  config: unknown
  /** The Symbols of the rows the Radar shows, in its order. */
  expected: string[]
}

export interface PresetParityFixture {
  note: string
  cards: PresetParityCard[]
  presets: PresetParityCase[]
}

/** The Radar's indicators for the fixture's cards, with their names. */
export function presetIndicators(cards: PresetParityCard[]): TickerIndicators[] {
  return cards.map((c) => ({ ...cardIndicators(c.input), name: c.name }))
}

/** The Symbols the Radar shows under `config` on `indicators`, in order, with no Trades. */
export function presetRowsExpected(config: unknown, indicators: TickerIndicators[]): string[] {
  const view = withoutTrades(mergeWithDefault(config))
  return applyGroupedView(indicators, {}, {}, view).indicators.map((i) => i.symbol)
}
