import { describe, expect, it } from 'vitest'
import { SimulationStore } from '../SimulationStore'
import { disclosure } from '../disclosure'
import { InMemorySimulationRepository } from '../testing/InMemorySimulationRepository'
import { REVEAL, TRAINING_RECORD, blindStored } from '../testing/fixtures'

describe('SimulationStore', () => {
  it('loads the Simulations and the Training Record', async () => {
    const repo = new InMemorySimulationRepository(
      [blindStored({ id: 1 }), blindStored({ id: 2, status: 'revealed' }, REVEAL)],
      TRAINING_RECORD,
    )
    const store = new SimulationStore(repo)
    await store.loadList()
    expect(store.simulations$.get().map((s) => s.id)).toEqual([2, 1])
    expect(store.trainingRecord$.get()).toEqual(TRAINING_RECORD)
    expect(store.listLoading$.get()).toBe(false)
  })

  it('keeps the list when the Training Record fails, and says why', async () => {
    const repo = new InMemorySimulationRepository([blindStored()], TRAINING_RECORD)
    repo.failing.fetchTrainingRecord = 'Record unavailable'
    const store = new SimulationStore(repo)
    await store.loadList()
    expect(store.simulations$.get()).toHaveLength(1)
    expect(store.recordError$.get()).toBe('Record unavailable')
    expect(store.listError$.get()).toBeNull()
  })

  it("reviews a running Simulation without asking for its Reveal", async () => {
    const repo = new InMemorySimulationRepository([blindStored()])
    const store = new SimulationStore(repo)
    await store.loadReview(1)
    const review = store.review$.get()
    expect(review?.reveal).toBeNull()
    expect(review?.transactions?.[1].rationale).toBe('Strong momentum, RSI turning up')
    expect(review?.performance).toHaveLength(6)
    expect(repo.revealReads).toBe(0)
  })

  it('reviews a revealed Simulation with its Reveal', async () => {
    const repo = new InMemorySimulationRepository([blindStored({ status: 'revealed' }, REVEAL)])
    const store = new SimulationStore(repo)
    await store.loadReview(1)
    expect(store.review$.get()?.reveal).toEqual(REVEAL)
  })

  it('shows what loaded when one part fails', async () => {
    const repo = new InMemorySimulationRepository([blindStored()])
    repo.failing.fetchPortfolio = "The Simulated Portfolio can't be valued right now"
    const store = new SimulationStore(repo)
    await store.loadReview(1)
    const review = store.review$.get()
    expect(review?.portfolio).toBeNull()
    expect(review?.transactions).toHaveLength(2)
    expect(review?.errors).toEqual(["The Simulated Portfolio can't be valued right now"])
  })

  it('reports a Simulation it cannot find', async () => {
    const store = new SimulationStore(new InMemorySimulationRepository())
    await store.loadReview(5)
    expect(store.review$.get()).toBeNull()
    expect(store.reviewError$.get()).toBe('Simulation 5 not found')
  })
})

describe('disclosure', () => {
  it('discloses nothing before the Reveal', () => {
    for (const reveal of [null, { status: 'pending' as const }, { status: 'failed' as const, failure: 'x' }]) {
      const d = disclosure(reveal)
      expect(d.revealed).toBe(false)
      expect(d.instrument('Instrument 17')).toBeNull()
      expect(d.date(1)).toBeNull()
    }
  })

  it("maps a revealed Simulation's aliases and sessions", () => {
    const d = disclosure(REVEAL)
    expect(d.revealed).toBe(true)
    expect(d.instrument('Instrument 17')?.symbol).toBe('ACME')
    expect(d.instrument('Benchmark A')?.symbol).toBe('^GSPC')
    expect(d.instrument('ACME')?.name).toBe('Acme Corp')
    expect(d.instrument('Instrument 99')).toBeNull()
    expect(d.date(1)).toBe('2019-06-04')
    expect(d.date(99)).toBeNull()
  })
})
