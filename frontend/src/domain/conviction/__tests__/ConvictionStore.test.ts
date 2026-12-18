import { describe, expect, it } from 'vitest'
import { ConvictionStore } from '../ConvictionStore'
import { InMemoryConvictionRepository } from '../testing/InMemoryConvictionRepository'

function setup() {
  const repo = new InMemoryConvictionRepository()
  const store = new ConvictionStore(repo)
  return { repo, store }
}

describe('ConvictionStore', () => {
  it('loads the signed-in user\'s Convictions when scoped to them', async () => {
    const { repo, store } = setup()
    await repo.setConviction('ASML', 2)

    await store.scopeToUser(1)

    expect(store.valueOf('ASML')).toBe(2)
    expect(store.valueOf('asml')).toBe(2)
    expect(store.valueOf('SPY')).toBeNull()
  })

  it('sets, changes and clears, keeping the dated history newest first', async () => {
    const { repo, store } = setup()
    await store.scopeToUser(1)

    repo.now = new Date('2026-11-12T12:00:00')
    await store.set('ASML', -1)
    repo.now = new Date('2026-12-03T12:00:00')
    await store.set('ASML', 1)
    expect(store.valueOf('ASML')).toBe(1)

    repo.now = new Date('2026-12-10T12:00:00')
    await store.set('ASML', null)
    expect(store.valueOf('ASML')).toBeNull()
    expect(store.of('ASML')?.history.map((e) => e.value)).toEqual([null, 1, -1])
  })

  it('never shows another user\'s Convictions', async () => {
    const { repo, store } = setup()
    await store.scopeToUser(1)
    await store.set('ASML', 2)

    repo.userId = 2
    await store.scopeToUser(2)
    expect(store.valueOf('ASML')).toBeNull()
    expect(store.of('ASML')).toBeUndefined()

    repo.userId = 1
    await store.scopeToUser(1)
    expect(store.valueOf('ASML')).toBe(2)
  })

  it('clears on logout', async () => {
    const { store } = setup()
    await store.scopeToUser(1)
    await store.set('ASML', 1)

    await store.scopeToUser(null)
    expect(store.bySymbol$.get()).toEqual({})
  })

  it('drops a load that finishes after the user changed', async () => {
    const { repo, store } = setup()
    await repo.setConviction('ASML', 2)
    const loading = store.scopeToUser(1)
    repo.userId = 2
    await store.scopeToUser(2)
    await loading
    expect(store.valueOf('ASML')).toBeNull()
  })

  it('keeps the value and reports the error when saving fails', async () => {
    const { repo, store } = setup()
    await store.scopeToUser(1)
    await store.set('ASML', 1)

    repo.failNext = 'Server down'
    await store.set('ASML', 2)

    expect(store.valueOf('ASML')).toBe(1)
    expect(store.errorOf('ASML')).toBe('Server down')
    expect(store.isSaving('ASML')).toBe(false)

    await store.set('ASML', 2)
    expect(store.errorOf('ASML')).toBeNull()
  })
})
