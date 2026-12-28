import { DEFAULT_VIEW_STATE, type RadarViewState, type SortKey } from './types'

/** The sort keys that read only the card; every other one reads Trades. */
export const CARD_SORT_KEYS: readonly SortKey[] = [
  'symbol',
  'lrSlope50',
  'momentum',
  'cleanMomentum',
  'rsi',
  'divergenceStrength',
]

/**
 * A view with everything about Trades set aside, for a Radar without them (a
 * Simulation's, on a past date): the activity filter and the trade filters
 * pass everything, there is no flat view, and a trade sort key falls back to
 * the default sort. The backend's simulation engine applies a Preset the same
 * way (`simulation/engine/presets.py`; `presetParity.test.ts` holds them
 * together).
 */
export function withoutTrades(view: RadarViewState): RadarViewState {
  return {
    ticker: { ...view.ticker, activity: DEFAULT_VIEW_STATE.ticker.activity },
    trade: DEFAULT_VIEW_STATE.trade,
    sort: CARD_SORT_KEYS.includes(view.sort.key) ? view.sort : DEFAULT_VIEW_STATE.sort,
    flatView: false,
  }
}
