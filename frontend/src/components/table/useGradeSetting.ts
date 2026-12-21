import { useEffect } from 'react'
import { useVigorThresholdStore } from '../../container/ContainerContext'
import type { VigorThresholdScope } from '../../domain/grade/IVigorThresholdRepository'
import type { GradeSetting } from './GradeHeader'

/**
 * The signed-in user's Vigor Threshold for a Portfolio or Basket as a table's
 * Grade setting: loaded on first use, changed through the store (applied at
 * once, saved, reverted on failure). Call from an observer component.
 */
export function useGradeSetting(kind: VigorThresholdScope['kind'], id: number): GradeSetting {
  const store = useVigorThresholdStore()
  useEffect(() => {
    store.ensure({ kind, id })
  }, [store, kind, id])
  const scope = { kind, id }
  return {
    threshold: store.of(scope),
    onChange: (threshold) => store.set(scope, threshold),
    saving: store.isSaving(scope),
    error: store.errorOf(scope),
  }
}
