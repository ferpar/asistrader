import { useLayoutEffect, useRef, useState } from 'react'

const VIEWPORT_PAD = 8
const GAP = 6

/**
 * A hover/focus popover fixed-positioned against its anchor, so a table's
 * scrolling box doesn't clip it: right-aligned under the anchor (above it when
 * there's no room below), clamped into the viewport once it can be measured.
 * The place depends only on the anchor and the popover, so re-running settles.
 */
export function useAnchoredPopover<A extends HTMLElement = HTMLSpanElement, P extends HTMLElement = HTMLSpanElement>() {
  const anchorRef = useRef<A>(null)
  const popRef = useRef<P>(null)
  const [pos, setPos] = useState<{ left: number; top: number } | null>(null)

  const open = () => {
    const rect = anchorRef.current?.getBoundingClientRect()
    if (rect) setPos({ left: rect.left, top: rect.bottom + GAP })
  }
  const close = () => setPos(null)

  useLayoutEffect(() => {
    if (!pos || !popRef.current || !anchorRef.current) return
    const pop = popRef.current.getBoundingClientRect()
    const anchor = anchorRef.current.getBoundingClientRect()
    const maxLeft = window.innerWidth - pop.width - VIEWPORT_PAD
    const left = Math.max(VIEWPORT_PAD, Math.min(anchor.right - pop.width, maxLeft))
    const below = anchor.bottom + GAP
    const top =
      below + pop.height > window.innerHeight - VIEWPORT_PAD
        ? Math.max(VIEWPORT_PAD, anchor.top - pop.height - GAP)
        : below
    if (left !== pos.left || top !== pos.top) setPos({ left, top })
  }, [pos])

  /** Props for the anchor: open on hover or focus, close on leaving. */
  const anchorProps = {
    ref: anchorRef,
    onMouseEnter: open,
    onMouseLeave: close,
    onFocus: open,
    onBlur: close,
  }
  return { anchorProps, popRef, pos }
}
