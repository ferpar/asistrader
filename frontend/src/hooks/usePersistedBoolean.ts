import { useEffect, useState } from 'react'

const STORAGE_PREFIX = 'asistrader:'

/**
 * A boolean kept in localStorage under `asistrader:<key>`, so it survives a
 * reload. When storage is unavailable (private mode, blocked, full) it
 * silently falls back to `defaultValue` and stops saving.
 */
export function usePersistedBoolean(key: string, defaultValue: boolean) {
  const storageKey = STORAGE_PREFIX + key
  const [value, setValue] = useState<boolean>(() => {
    try {
      const raw = localStorage.getItem(storageKey)
      return raw === null ? defaultValue : raw === '1'
    } catch {
      return defaultValue
    }
  })
  useEffect(() => {
    try {
      localStorage.setItem(storageKey, value ? '1' : '0')
    } catch {
      // non-fatal: the value just won't survive a reload
    }
  }, [storageKey, value])
  return [value, setValue] as const
}
