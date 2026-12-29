import { useEffect, useState } from 'react'

const STORAGE_PREFIX = 'asistrader:'

/**
 * The text of an input, kept in localStorage under `asistrader:<key>` like
 * usePersistedBoolean, so it survives a reload. Only valid text is saved: while
 * the input is empty or half-typed the last valid one stays stored. A stored
 * text that isn't valid, or unavailable storage, falls back to `defaultValue`.
 * `isValid` must be a stable function.
 */
export function usePersistedText(key: string, defaultValue: string, isValid: (text: string) => boolean) {
  const storageKey = STORAGE_PREFIX + key
  const [value, setValue] = useState<string>(() => {
    try {
      const raw = localStorage.getItem(storageKey)
      return raw !== null && isValid(raw) ? raw : defaultValue
    } catch {
      return defaultValue
    }
  })
  useEffect(() => {
    if (!isValid(value)) return
    try {
      localStorage.setItem(storageKey, value)
    } catch {
      // non-fatal: the text just won't survive a reload
    }
  }, [storageKey, value, isValid])
  return [value, setValue] as const
}
