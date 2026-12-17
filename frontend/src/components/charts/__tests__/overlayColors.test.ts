import { describe, it, expect } from 'vitest'
import {
  basketColor,
  benchmarkColor,
  overlayColor,
  pickOverlay,
  toggleOverlay,
  unpickOverlay,
  withPickOrder,
  type OverlayPick,
  type OverlaySelection,
} from '../overlayColors'

const pickAll = (keys: string[], start: OverlayPick[] = []) => keys.reduce(pickOverlay, start)
const byPickOrder = (picks: OverlayPick[]): OverlaySelection => ({ byPickOrder: true, picks })
const fixed = (picks: OverlayPick[]): OverlaySelection => ({ byPickOrder: false, picks })

describe('overlay colours by pick order', () => {
  it('hands out the overlay colours in the order chips are picked, indices and Baskets together', () => {
    const selection = byPickOrder(pickAll(['index:^GSPC', 'basket:3', 'index:^IXIC']))
    expect(overlayColor(selection, 'index:^GSPC', 'fixed')).toBe('var(--series-2)')
    expect(overlayColor(selection, 'basket:3', 'fixed')).toBe('var(--series-3)')
    expect(overlayColor(selection, 'index:^IXIC', 'fixed')).toBe('var(--series-4)')
  })

  it('frees an unpicked colour and gives it to the next pick', () => {
    let picks = pickAll(['index:A', 'index:B', 'basket:1'])
    picks = unpickOverlay(picks, 'index:B')
    picks = pickOverlay(picks, 'basket:2')
    const selection = byPickOrder(picks)
    expect(overlayColor(selection, 'index:A', 'fixed')).toBe('var(--series-2)')
    expect(overlayColor(selection, 'basket:2', 'fixed')).toBe('var(--series-3)')
    expect(overlayColor(selection, 'basket:1', 'fixed')).toBe('var(--series-4)')
    // The pick after that takes the next free colour, not a repeat.
    picks = pickOverlay(picks, 'index:C')
    expect(overlayColor(byPickOrder(picks), 'index:C', 'fixed')).toBe('var(--series-5)')
  })

  it('reuses the lowest freed colour first', () => {
    let picks = pickAll(['a', 'b', 'c', 'd'])
    picks = unpickOverlay(unpickOverlay(picks, 'c'), 'a')
    picks = pickAll(['e', 'f'], picks)
    expect(picks.map((p) => [p.key, p.slot])).toEqual([
      ['b', 1],
      ['d', 3],
      ['e', 0],
      ['f', 2],
    ])
  })

  it('gives every overlay a distinct colour and caps the selection at 7', () => {
    const keys = ['a', 'b', 'c', 'd', 'e', 'f', 'g']
    let picks: OverlayPick[] = []
    for (const k of keys) picks = toggleOverlay(byPickOrder(picks), k)
    const colours = keys.map((k) => overlayColor(byPickOrder(picks), k, 'fixed'))
    expect(colours).toEqual([2, 3, 4, 5, 6, 7, 8].map((n) => `var(--series-${n})`))

    // An eighth pick is refused...
    expect(toggleOverlay(byPickOrder(picks), 'h')).toBe(picks)
    // ...until one is unpicked, and then it takes the freed colour.
    picks = toggleOverlay(byPickOrder(picks), 'c')
    picks = toggleOverlay(byPickOrder(picks), 'h')
    expect(overlayColor(byPickOrder(picks), 'h', 'fixed')).toBe('var(--series-4)')
  })

  it('switching pick order on drops the picks made past the 7th in fixed mode', () => {
    let picks: OverlayPick[] = []
    for (const k of 'abcdefghi') picks = toggleOverlay(fixed(picks), k)
    expect(picks).toHaveLength(9)
    expect(withPickOrder(picks).map((p) => p.key)).toEqual(['a', 'b', 'c', 'd', 'e', 'f', 'g'])
  })
})

describe('fixed overlay colours', () => {
  it('uses the colour of each overlay’s place in its list, whatever the pick order', () => {
    const selection = fixed(pickAll(['index:B', 'index:A']))
    expect(overlayColor(selection, 'index:B', benchmarkColor(1))).toBe('var(--series-3)')
    expect(overlayColor(selection, 'index:A', benchmarkColor(0))).toBe('var(--series-2)')
  })

  it('has no cap', () => {
    let picks: OverlayPick[] = []
    for (const k of 'abcdefghij') picks = toggleOverlay(fixed(picks), k)
    expect(picks).toHaveLength(10)
  })

  it('falls back to muted past the palette for indices, and cycles for Baskets', () => {
    expect(benchmarkColor(6)).toBe('var(--series-8)')
    expect(benchmarkColor(7)).toBe('var(--color-text-muted)')
    expect(basketColor(7)).toBe('var(--series-2)')
  })
})
