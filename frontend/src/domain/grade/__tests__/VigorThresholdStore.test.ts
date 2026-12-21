import { describe, expect, it } from 'vitest'
import { InMemoryVigorThresholdRepository } from '../testing/InMemoryVigorThresholdRepository'
import { VigorThresholdStore } from '../VigorThresholdStore'
import { DEFAULT_VIGOR_THRESHOLD } from '../types'

const PORTFOLIO = { kind: 'portfolio', id: 1 } as const
const BASKET = { kind: 'basket', id: 1 } as const

function setup() {
  const repo = new InMemoryVigorThresholdRepository()
  const store = new VigorThresholdStore(repo)
  return { repo, store }
}

describe('VigorThresholdStore', () => {
  it('reads the default until a scope has loaded', async () => {
    const { repo, store } = setup()
    await repo.setThreshold(PORTFOLIO, { base: 'average', margin: 4 })
    expect(store.of(PORTFOLIO)).toEqual(DEFAULT_VIGOR_THRESHOLD)

    await store.ensure(PORTFOLIO)

    expect(store.of(PORTFOLIO)).toEqual({ base: 'average', margin: 4 })
    expect(store.of(BASKET)).toEqual(DEFAULT_VIGOR_THRESHOLD)
  })

  it('loads a scope once', async () => {
    const { repo, store } = setup()
    await store.ensure(PORTFOLIO)
    await store.ensure(PORTFOLIO)
    expect(repo.calls).toBe(1)
  })

  it('applies a change at once and saves it', async () => {
    const { repo, store } = setup()
    const saving = store.set(BASKET, { base: 'fixed50', margin: 5 })
    expect(store.of(BASKET)).toEqual({ base: 'fixed50', margin: 5 })
    await saving
    expect(await repo.fetchThreshold(BASKET)).toEqual({ base: 'fixed50', margin: 5 })
    expect(store.isSaving(BASKET)).toBe(false)
  })

  it('reverts a change that fails to save, saying why', async () => {
    const { repo, store } = setup()
    repo.failNext = 'Server down'
    await store.set(PORTFOLIO, { base: 'average', margin: 1 })
    expect(store.of(PORTFOLIO)).toEqual(DEFAULT_VIGOR_THRESHOLD)
    expect(store.errorOf(PORTFOLIO)).toBe('Server down')
  })

  it('forgets everything on a user change', async () => {
    const { repo, store } = setup()
    await store.scopeToUser(1)
    await store.set(PORTFOLIO, { base: 'average', margin: 1 })
    repo.userId = 2
    await store.scopeToUser(2)
    expect(store.of(PORTFOLIO)).toEqual(DEFAULT_VIGOR_THRESHOLD)
    await store.ensure(PORTFOLIO)
    expect(store.of(PORTFOLIO)).toEqual(DEFAULT_VIGOR_THRESHOLD)
  })
})
