import { describe, expect, it } from 'vitest'
import { ApiKeyStore } from '../ApiKeyStore'
import { InMemoryApiKeyRepository } from '../testing/InMemoryApiKeyRepository'

function setup() {
  const repo = new InMemoryApiKeyRepository()
  const store = new ApiKeyStore(repo)
  return { repo, store }
}

describe('ApiKeyStore', () => {
  it('loads the live keys', async () => {
    const { repo, store } = setup()
    await repo.createApiKey('Claude')

    await store.load()

    expect(store.keys$.get().map((k) => k.name)).toEqual(['Claude'])
    expect(store.loading$.get()).toBe(false)
  })

  it('creates a key, lists it, and reveals the key itself until dismissed', async () => {
    const { store } = setup()
    await store.load()

    const created = await store.create('Claude')

    expect(created).toBe(true)
    expect(store.keys$.get().map((k) => k.name)).toEqual(['Claude'])
    expect(store.revealed$.get()).toEqual({ name: 'Claude', key: 'ast_secret-1' })

    store.dismissRevealed()
    expect(store.revealed$.get()).toBeNull()
  })

  it('reports a failed creation and reveals nothing', async () => {
    const { store } = setup()
    await store.create('Claude')
    store.dismissRevealed()

    const created = await store.create('Claude')

    expect(created).toBe(false)
    expect(store.createError$.get()).toBe("You already have an API key named 'Claude'")
    expect(store.revealed$.get()).toBeNull()
    expect(store.keys$.get()).toHaveLength(1)
  })

  it('revokes a key, dropping it from the list', async () => {
    const { store } = setup()
    await store.create('Claude')
    await store.create('Codex')
    const [claude] = store.keys$.get()

    await store.revoke(claude.id)

    expect(store.keys$.get().map((k) => k.name)).toEqual(['Codex'])
  })

  it('keeps a key whose revocation failed, with the reason', async () => {
    const { repo, store } = setup()
    await store.create('Claude')
    const [claude] = store.keys$.get()
    repo.failNext = 'Server down'

    await store.revoke(claude.id)

    expect(store.keys$.get()).toHaveLength(1)
    expect(store.revokeError$.get()).toBe('Server down')
  })

  it('reports a failed load', async () => {
    const { repo, store } = setup()
    repo.failNext = 'Server down'

    await store.load()

    expect(store.error$.get()).toBe('Server down')
  })

  it('forgets the revealed key and the previous list when it loads again', async () => {
    const { store } = setup()
    await store.create('Claude')

    const loading = store.load()
    expect(store.revealed$.get()).toBeNull()
    await loading

    expect(store.keys$.get().map((k) => k.name)).toEqual(['Claude'])
  })
})
