import { useLayoutEffect, useRef } from 'react'

/**
 * Keeps a table's header height in the `--docked-header-height` CSS variable
 * on its scrolling box, so group rows docked with Dock header on stick just
 * under the docked header. Put `boxRef` on the box and `headRef` on <thead>.
 */
export function useDockedHeaderHeight() {
  const boxRef = useRef<HTMLDivElement>(null)
  const headRef = useRef<HTMLTableSectionElement>(null)
  useLayoutEffect(() => {
    const box = boxRef.current
    const head = headRef.current
    if (!box || !head) return
    const update = () => box.style.setProperty('--docked-header-height', `${head.offsetHeight}px`)
    update()
    if (typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(update)
    observer.observe(head)
    return () => observer.disconnect()
  }, [])
  return { boxRef, headRef }
}
