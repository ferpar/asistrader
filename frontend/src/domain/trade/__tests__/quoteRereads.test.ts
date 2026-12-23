import { afterEach, beforeEach, describe, expect, it, vi, type Mock } from 'vitest'
import { QUOTE_REREAD_INTERVAL_MS, scheduleQuoteRereads } from '../quoteRereads'

const MINUTE = 60 * 1000

/** Drive the real Page Visibility API that jsdom exposes. */
function setVisibility(state: DocumentVisibilityState) {
  Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => state })
  document.dispatchEvent(new Event('visibilitychange'))
}

describe('scheduleQuoteRereads', () => {
  let lastRead: number | null
  let reread: Mock<[], Promise<void>>
  let stop: () => void

  const start = () => {
    stop = scheduleQuoteRereads({ reread, lastReadAt: () => lastRead })
  }

  beforeEach(() => {
    vi.useFakeTimers()
    lastRead = null
    // Like the store's, a re-read records when it settled.
    reread = vi.fn(async () => {
      lastRead = Date.now()
    })
    setVisibility('visible')
  })

  afterEach(() => {
    stop?.()
    vi.useRealTimers()
    delete (document as { visibilityState?: unknown }).visibilityState
  })

  it('re-reads every 15 minutes while the tab is visible', async () => {
    start()

    await vi.advanceTimersByTimeAsync(QUOTE_REREAD_INTERVAL_MS - 1)
    expect(reread).not.toHaveBeenCalled()

    await vi.advanceTimersByTimeAsync(1)
    expect(reread).toHaveBeenCalledTimes(1)

    await vi.advanceTimersByTimeAsync(QUOTE_REREAD_INTERVAL_MS)
    expect(reread).toHaveBeenCalledTimes(2)

    await vi.advanceTimersByTimeAsync(2 * QUOTE_REREAD_INTERVAL_MS)
    expect(reread).toHaveBeenCalledTimes(4)
  })

  it('counts from a read made elsewhere, so a page load pushes the next re-read back', async () => {
    start()

    await vi.advanceTimersByTimeAsync(10 * MINUTE)
    lastRead = Date.now() // a page read its Quotes

    await vi.advanceTimersByTimeAsync(14 * MINUTE)
    expect(reread).not.toHaveBeenCalled()

    await vi.advanceTimersByTimeAsync(1 * MINUTE)
    expect(reread).toHaveBeenCalledTimes(1)
  })

  it('does not re-read while the tab is hidden', async () => {
    start()
    setVisibility('hidden')

    await vi.advanceTimersByTimeAsync(3 * QUOTE_REREAD_INTERVAL_MS)

    expect(reread).not.toHaveBeenCalled()
  })

  it('re-reads straight away on becoming visible once 15 minutes have passed', async () => {
    start()
    setVisibility('hidden')
    await vi.advanceTimersByTimeAsync(40 * MINUTE)
    expect(reread).not.toHaveBeenCalled()

    setVisibility('visible')
    await vi.advanceTimersByTimeAsync(0)
    expect(reread).toHaveBeenCalledTimes(1)

    // Then back on the 15-minute rhythm from that read.
    await vi.advanceTimersByTimeAsync(QUOTE_REREAD_INTERVAL_MS - 1)
    expect(reread).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(1)
    expect(reread).toHaveBeenCalledTimes(2)
  })

  it('waits out the rest of the interval on becoming visible sooner', async () => {
    start()
    await vi.advanceTimersByTimeAsync(5 * MINUTE)
    setVisibility('hidden')
    await vi.advanceTimersByTimeAsync(4 * MINUTE)

    setVisibility('visible')
    await vi.advanceTimersByTimeAsync(0)
    expect(reread).not.toHaveBeenCalled()

    await vi.advanceTimersByTimeAsync(6 * MINUTE)
    expect(reread).toHaveBeenCalledTimes(1)
  })

  it('re-reads only once for several visibility changes after a long absence', async () => {
    start()
    setVisibility('hidden')
    await vi.advanceTimersByTimeAsync(30 * MINUTE)

    setVisibility('visible')
    setVisibility('hidden')
    setVisibility('visible')
    await vi.advanceTimersByTimeAsync(0)

    expect(reread).toHaveBeenCalledTimes(1)
  })

  it('never overlaps: the next re-read waits for the running one to settle', async () => {
    let settle: () => void = () => {}
    reread.mockImplementation(
      () =>
        new Promise<void>((resolve) => {
          settle = () => {
            lastRead = Date.now()
            resolve()
          }
        }),
    )
    start()

    await vi.advanceTimersByTimeAsync(QUOTE_REREAD_INTERVAL_MS)
    expect(reread).toHaveBeenCalledTimes(1)

    // Still running an hour later, and a visibility change doesn't start another.
    await vi.advanceTimersByTimeAsync(60 * MINUTE)
    setVisibility('hidden')
    setVisibility('visible')
    await vi.advanceTimersByTimeAsync(0)
    expect(reread).toHaveBeenCalledTimes(1)

    settle()
    await vi.advanceTimersByTimeAsync(QUOTE_REREAD_INTERVAL_MS)
    expect(reread).toHaveBeenCalledTimes(2)
  })

  it('keeps its rhythm when a re-read reads nothing or fails', async () => {
    // With no active Trades nothing is fetched, so the last read never moves.
    reread.mockImplementation(async () => {})
    start()

    await vi.advanceTimersByTimeAsync(QUOTE_REREAD_INTERVAL_MS)
    expect(reread).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(QUOTE_REREAD_INTERVAL_MS - 1)
    expect(reread).toHaveBeenCalledTimes(1)

    reread.mockRejectedValueOnce(new Error('down'))
    await vi.advanceTimersByTimeAsync(1)
    expect(reread).toHaveBeenCalledTimes(2)
    await vi.advanceTimersByTimeAsync(QUOTE_REREAD_INTERVAL_MS)
    expect(reread).toHaveBeenCalledTimes(3)
  })

  it('stops re-reading and listening once stopped', async () => {
    start()
    stop()

    await vi.advanceTimersByTimeAsync(2 * QUOTE_REREAD_INTERVAL_MS)
    setVisibility('hidden')
    setVisibility('visible')
    await vi.advanceTimersByTimeAsync(0)

    expect(reread).not.toHaveBeenCalled()
  })
})
