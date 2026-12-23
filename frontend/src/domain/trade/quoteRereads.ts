/**
 * Re-reading the Quotes of active Trades while a page is open (ADR 0010).
 *
 * Quotes are read when a page loads or the Trades change, so a page left open
 * all day would go stale. Tickbase serves stored Quotes, refreshed hourly, so
 * re-reading them costs no Yahoo call (Yahoo mode, local development only,
 * still fetches them live): while the tab is visible they are read
 * again once `QUOTE_REREAD_INTERVAL_MS` has passed since the last read. A
 * hidden tab reads nothing; when it becomes visible and the last read is that
 * old, one read runs straight away.
 */

/** How long after the last read the Quotes are read again. */
export const QUOTE_REREAD_INTERVAL_MS = 15 * 60 * 1000

/** Whether the tab is visible, and a way to hear when that changes. */
export interface PageVisibility {
  isVisible(): boolean
  /** Calls `listener` whenever visibility changes; returns an unsubscribe. */
  onChange(listener: () => void): () => void
}

/** The Page Visibility API of the current document. */
export const documentVisibility: PageVisibility = {
  isVisible: () => document.visibilityState === 'visible',
  onChange: (listener) => {
    document.addEventListener('visibilitychange', listener)
    return () => document.removeEventListener('visibilitychange', listener)
  },
}

export interface QuoteRereadOptions {
  /** Reads the Quotes again. Never runs twice at once: the next read is only
   *  scheduled once this one settles. */
  reread: () => Promise<void>
  /** When the Quotes were last read (by this schedule or by any page), in
   *  ms since the epoch; null if never. A read that happens elsewhere pushes
   *  the next re-read back. */
  lastReadAt: () => number | null
  visibility?: PageVisibility
}

/**
 * Start re-reading. Returns a function that stops it. The interval counts
 * from the last read, or from now when there has been none (the page reads
 * its Quotes on load).
 */
export function scheduleQuoteRereads({
  reread,
  lastReadAt,
  visibility = documentVisibility,
}: QuoteRereadOptions): () => void {
  // The latest of: the start, and the end of each re-read made here (which
  // may not move `lastReadAt`, e.g. with no active Trades to quote).
  let baseline = Date.now()
  const dueAt = () => Math.max(lastReadAt() ?? baseline, baseline) + QUOTE_REREAD_INTERVAL_MS
  let timer: ReturnType<typeof setTimeout> | null = null
  let reading = false
  let stopped = false

  const clear = () => {
    if (timer !== null) clearTimeout(timer)
    timer = null
  }

  /** Wait until the read is due (at once if it already is), unless hidden or
   *  a read is running: that read schedules the next when it settles. */
  const arm = () => {
    clear()
    if (stopped || reading || !visibility.isVisible()) return
    timer = setTimeout(tick, Math.max(0, dueAt() - Date.now()))
  }

  const tick = () => {
    timer = null
    if (stopped || !visibility.isVisible()) return
    // A page read the Quotes since this was armed: wait out the rest.
    if (dueAt() > Date.now()) return arm()
    reading = true
    reread()
      .catch(() => {})
      .finally(() => {
        reading = false
        baseline = Date.now()
        arm()
      })
  }

  const unsubscribe = visibility.onChange(arm)
  arm()

  return () => {
    stopped = true
    clear()
    unsubscribe()
  }
}
