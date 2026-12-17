import { useCallback, useEffect, useMemo, useState } from 'react'
import { toggleOverlay, withPickOrder, type OverlayPick, type OverlaySelection } from './overlayColors'

/** Browser-storage key of the "Colour by pick order" toggle, shared by every overlay chart. */
export const PICK_ORDER_STORAGE_KEY = 'asistrader:overlay-colour-by-pick-order'

function readPickOrder(): boolean {
  try {
    return localStorage.getItem(PICK_ORDER_STORAGE_KEY) !== '0'
  } catch {
    return true
  }
}

/**
 * The overlays picked on one chart, and the "Colour by pick order" toggle
 * (on by default, remembered in browser storage; it still works without
 * storage, just not across reloads).
 */
export function useOverlaySelection() {
  const [byPickOrder, setByPickOrderState] = useState<boolean>(readPickOrder)
  const [picks, setPicks] = useState<OverlayPick[]>([])

  useEffect(() => {
    try {
      localStorage.setItem(PICK_ORDER_STORAGE_KEY, byPickOrder ? '1' : '0')
    } catch {
      // non-fatal
    }
  }, [byPickOrder])

  const selection = useMemo<OverlaySelection>(() => ({ byPickOrder, picks }), [byPickOrder, picks])

  const toggle = useCallback(
    (key: string) => setPicks((current) => toggleOverlay({ byPickOrder, picks: current }, key)),
    [byPickOrder],
  )

  const setByPickOrder = useCallback((on: boolean) => {
    setByPickOrderState(on)
    if (on) setPicks(withPickOrder)
  }, [])

  return { selection, toggle, setByPickOrder }
}
