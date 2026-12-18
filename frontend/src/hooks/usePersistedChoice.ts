import { useEffect, useState } from 'react'

const STORAGE_PREFIX = 'asistrader:'

/**
 * One of `choices`, kept in localStorage under `asistrader:<key>` like
 * usePersistedBoolean, so it survives a reload. A stored value that is no
 * longer a choice, or unavailable storage, falls back to `defaultValue`.
 */
export function usePersistedChoice<T extends string>(key: string, choices: readonly T[], defaultValue: T) {
  const storageKey = STORAGE_PREFIX + key
  const [value, setValue] = useState<T>(() => {
    try {
      const raw = localStorage.getItem(storageKey)
      return choices.find((c) => c === raw) ?? defaultValue
    } catch {
      return defaultValue
    }
  })
  useEffect(() => {
    try {
      localStorage.setItem(storageKey, value)
    } catch {
      // non-fatal: the choice just won't survive a reload
    }
  }, [storageKey, value])
  return [value, setValue] as const
}
