import { afterEach, beforeEach, describe, it, expect, vi } from 'vitest'
import { renderHook, act } from '@testing-library/react'
import { usePersistedBoolean } from '../usePersistedBoolean'

describe('usePersistedBoolean', () => {
  beforeEach(() => localStorage.clear())
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('starts at the default when nothing is saved', () => {
    expect(renderHook(() => usePersistedBoolean('t:a', true)).result.current[0]).toBe(true)
    expect(renderHook(() => usePersistedBoolean('t:b', false)).result.current[0]).toBe(false)
  })

  it('saves under the asistrader: prefix and survives a remount', () => {
    const first = renderHook(() => usePersistedBoolean('t:a', true))
    act(() => first.result.current[1](false))
    expect(localStorage.getItem('asistrader:t:a')).toBe('0')
    first.unmount()

    const second = renderHook(() => usePersistedBoolean('t:a', true))
    expect(second.result.current[0]).toBe(false)
  })

  it('keeps each key separate', () => {
    const a = renderHook(() => usePersistedBoolean('t:a', true))
    act(() => a.result.current[1](false))
    expect(renderHook(() => usePersistedBoolean('t:b', true)).result.current[0]).toBe(true)
  })

  it('falls back to the default, and still toggles, when storage throws', () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('denied')
    })
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('denied')
    })

    const { result } = renderHook(() => usePersistedBoolean('t:a', true))
    expect(result.current[0]).toBe(true)
    act(() => result.current[1](false))
    expect(result.current[0]).toBe(false)
  })
})
