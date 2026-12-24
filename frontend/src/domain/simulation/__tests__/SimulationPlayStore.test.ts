import { afterEach, describe, expect, it, vi } from 'vitest'
import { SimulationPlayStore } from '../SimulationPlayStore'
import { mapSimulatedRadar } from '../simulatedRadar'
import { InMemorySimulationPlayRepository } from '../testing/InMemorySimulationPlayRepository'
import { blindCardDTO, radarDTO } from '../testing/cardFixtures'

const READY = mapSimulatedRadar(radarDTO({ date: null, instruments: [blindCardDTO('Instrument 17')], benchmark: null }))

async function startedBlind(pollMs = 1000) {
  const repo = new InMemorySimulationPlayRepository()
  const store = new SimulationPlayStore(repo, pollMs)
  const simulation = await store.start({ mode: 'blind', horizonMonths: 3 })
  return { repo, store, id: simulation!.id }
}

const flush = () => new Promise((resolve) => setTimeout(resolve, 0))

afterEach(() => {
  vi.useRealTimers()
})

describe('SimulationPlayStore', () => {
  it('starts a Simulation with its settings and returns it', async () => {
    const { repo, store } = await startedBlind()
    expect(repo.started).toEqual([{ mode: 'blind', horizonMonths: 3 }])
    expect(store.startError$.get()).toBeNull()
  })

  it("says why a start was refused, and starts nothing", async () => {
    const repo = new InMemorySimulationPlayRepository()
    repo.failing.startSimulation = 'Unknown Benchmark: NOPE'
    const store = new SimulationPlayStore(repo)
    expect(await store.start({ mode: 'named', horizonMonths: 6, benchmark: 'NOPE' })).toBeNull()
    expect(store.startError$.get()).toBe('Unknown Benchmark: NOPE')
  })

  it('opens a Simulation: settings, Radar and Simulated Portfolio', async () => {
    const { repo, store, id } = await startedBlind()
    repo.find(id).radar = READY
    await store.open(id)
    expect(store.simulation$.get()?.id).toBe(id)
    expect(store.radar$.get()?.status).toBe('ready')
    expect(store.portfolio$.get()?.cash.toNumber()).toBe(10000)
    expect(store.loading$.get()).toBe(false)
    store.close()
  })

  it('polls a pending Radar until the worker stores it, then stops', async () => {
    vi.useFakeTimers()
    const { repo, store, id } = await startedBlind(1000)
    await store.open(id)
    expect(store.radar$.get()?.status).toBe('pending')
    const reads = repo.radarReads

    await vi.advanceTimersByTimeAsync(1000)
    expect(repo.radarReads).toBe(reads + 1)
    repo.find(id).radar = READY
    await vi.advanceTimersByTimeAsync(1000)
    expect(store.radar$.get()?.status).toBe('ready')
    await vi.advanceTimersByTimeAsync(5000)
    expect(repo.radarReads).toBe(reads + 2)
    store.close()
  })

  it('stops polling once closed', async () => {
    vi.useFakeTimers()
    const { repo, store, id } = await startedBlind(1000)
    await store.open(id)
    store.close()
    const reads = repo.radarReads
    await vi.advanceTimersByTimeAsync(5000)
    expect(repo.radarReads).toBe(reads)
  })

  it('places a Buy with its Rationale and shows it pending, its Cash set aside', async () => {
    const { repo, store, id } = await startedBlind()
    repo.find(id).radar = READY
    await store.open(id)

    const ok = await store.placeOrder({ side: 'buy', instrument: 'Instrument 17', amount: 2500, rationale: 'Breakout' })

    expect(ok).toBe(true)
    const [pending] = store.portfolio$.get()!.pendingOrders
    expect(pending).toMatchObject({ side: 'buy', instrument: 'Instrument 17', rationale: 'Breakout' })
    expect(store.portfolio$.get()!.availableCash.toNumber()).toBe(7500)
    store.close()
  })

  it("keeps the server's reason when an order is refused", async () => {
    const { repo, store, id } = await startedBlind()
    repo.find(id).radar = READY
    await store.open(id)
    repo.failing.placeOrder = 'Not enough Cash'

    expect(await store.placeOrder({ side: 'sell', instrument: 'Instrument 17', fraction: 0.5 })).toBe(false)
    expect(store.actionError$.get()).toBe('Not enough Cash')
    expect(store.busy$.get()).toBe(false)
    store.close()
  })

  it('cancels a pending order', async () => {
    const { repo, store, id } = await startedBlind()
    repo.find(id).radar = READY
    await store.open(id)
    await store.placeOrder({ side: 'buy', instrument: 'Instrument 17', amount: 100 })
    const [order] = store.portfolio$.get()!.pendingOrders

    await store.cancelOrder(order.id)

    expect(store.portfolio$.get()!.pendingOrders).toEqual([])
    expect(store.portfolio$.get()!.availableCash.toNumber()).toBe(10000)
    store.close()
  })

  it('advances the clock: the new date, its Radar pending again, the orders closed', async () => {
    const { repo, store, id } = await startedBlind()
    repo.find(id).radar = READY
    await store.open(id)
    await store.placeOrder({ side: 'buy', instrument: 'Instrument 17', amount: 100 })

    await store.advance(5)

    expect(store.simulation$.get()?.sessionsElapsed).toBe(5)
    expect(store.radar$.get()?.status).toBe('pending')
    expect(store.portfolio$.get()?.pendingOrders).toEqual([])
    store.close()
  })

  it('refuses a short advance as the server does, moving nothing', async () => {
    const { repo, store, id } = await startedBlind()
    repo.find(id).radar = READY
    await store.open(id)

    await store.advance(2)

    expect(store.actionError$.get()).toMatch(/at least 5/)
    expect(store.simulation$.get()?.sessionsElapsed).toBe(0)
    store.close()
  })

  it('advances to the Horizon, where the Simulation is revealing and the Radar no longer read', async () => {
    const { repo, store, id } = await startedBlind()
    repo.find(id).radar = READY
    await store.open(id)
    const reads = repo.radarReads

    await store.advance('horizon')
    await flush()

    expect(store.simulation$.get()?.status).toBe('revealing')
    expect(repo.radarReads).toBe(reads)
    store.close()
  })
})
