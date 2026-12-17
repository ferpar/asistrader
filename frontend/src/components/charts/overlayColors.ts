/**
 * Colours of the overlays on a rebased chart (indices and Baskets drawn over
 * the charted series, which keeps `--series-1`). Two modes:
 *
 * - **By pick order** (the default): the 7 overlay colours `--series-2..8` are
 *   handed out as chips are picked, indices and Baskets alike; unpicking frees
 *   a colour for the next pick, and at most 7 overlays are shown at once, so
 *   every overlay on screen has its own colour.
 * - **Fixed**: each overlay takes the colour of its place in its own list, so
 *   toggling one never repaints the others, with no cap (colours may repeat).
 */

/** How many overlay colours there are: `--series-2` to `--series-8`. */
export const OVERLAY_COLOR_COUNT = 7

/** Colour slot `n` (0-based) of the overlay palette. */
export function slotColor(slot: number): string {
  return `var(--series-${slot + 2})`
}

/**
 * Fixed mode, indices: the colour of the index's place in the index list.
 * Past the palette, indices fall back to the muted ink rather than a
 * generated hue.
 */
export function benchmarkColor(colorIndex: number): string {
  return colorIndex < OVERLAY_COLOR_COUNT ? slotColor(colorIndex) : 'var(--color-text-muted)'
}

/**
 * Fixed mode, Baskets: the colour of the Basket's place in the Basket list,
 * cycling through the palette; charts draw them dashed so a Basket never reads
 * as the index sharing its hue.
 */
export function basketColor(colorIndex: number): string {
  return slotColor(colorIndex % OVERLAY_COLOR_COUNT)
}

/** Identifies one overlay across both chip groups. */
export const indexKey = (symbol: string): string => `index:${symbol}`
export const basketKey = (id: number): string => `basket:${id}`
export const isBasketKey = (key: string): boolean => key.startsWith('basket:')

/**
 * An overlay that is picked, and the colour slot it holds: the lowest slot
 * free when it was picked, or null when all 7 were taken (only possible in
 * fixed mode, which has no cap).
 */
export interface OverlayPick {
  key: string
  slot: number | null
}

/** What is overlaid, in pick order, and how it is coloured. */
export interface OverlaySelection {
  byPickOrder: boolean
  picks: OverlayPick[]
}

export function isPicked(selection: OverlaySelection, key: string): boolean {
  return selection.picks.some((p) => p.key === key)
}

/** Pick-order mode only: all 7 colours are in use, so nothing more can be picked. */
export function isFull(selection: OverlaySelection): boolean {
  return selection.byPickOrder && selection.picks.length >= OVERLAY_COLOR_COUNT
}

/** Adds `key` with the lowest free slot (null if none is free). */
export function pickOverlay(picks: OverlayPick[], key: string): OverlayPick[] {
  if (picks.some((p) => p.key === key)) return picks
  const taken = new Set(picks.map((p) => p.slot))
  let slot: number | null = null
  for (let s = 0; s < OVERLAY_COLOR_COUNT; s++) {
    if (!taken.has(s)) {
      slot = s
      break
    }
  }
  return [...picks, { key, slot }]
}

/** Removes `key`, freeing its slot for the next pick. */
export function unpickOverlay(picks: OverlayPick[], key: string): OverlayPick[] {
  return picks.filter((p) => p.key !== key)
}

/** Picks or unpicks `key`; when the selection is full, a new pick is refused. */
export function toggleOverlay(selection: OverlaySelection, key: string): OverlayPick[] {
  if (isPicked(selection, key)) return unpickOverlay(selection.picks, key)
  if (isFull(selection)) return selection.picks
  return pickOverlay(selection.picks, key)
}

/**
 * Switching pick-order mode on drops the picks that hold no colour (made in
 * fixed mode past the 7th), so the rest keep their distinct colours.
 */
export function withPickOrder(picks: OverlayPick[]): OverlayPick[] {
  return picks.filter((p) => p.slot !== null)
}

/** The colour an overlay is drawn in: its slot by pick order, else `fixedColor`. */
export function overlayColor(selection: OverlaySelection, key: string, fixedColor: string): string {
  if (!selection.byPickOrder) return fixedColor
  const slot = selection.picks.find((p) => p.key === key)?.slot ?? null
  return slot === null ? 'var(--color-text-muted)' : slotColor(slot)
}

/** The colour of the index at `listIndex` in the index list. */
export function indexOverlayColor(selection: OverlaySelection, symbol: string, listIndex: number): string {
  return overlayColor(selection, indexKey(symbol), benchmarkColor(listIndex))
}

/** The colour of the Basket at `listIndex` in the Basket list. */
export function basketOverlayColor(selection: OverlaySelection, id: number, listIndex: number): string {
  return overlayColor(selection, basketKey(id), basketColor(listIndex))
}
