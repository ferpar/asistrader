import { describe, expect, it } from 'vitest'
import { DEFAULT_VIEW_STATE, mergeWithDefault, type RadarViewState } from '../../radar/filterSort'
import { pivotDay, sessionsAgoLabel } from '../../../components/radar/rsiHelpers'
import { mapSimulatedRadar, simulatedRadarRows, toIndicators, toSimulatedCard } from '../simulatedRadar'
import { blindCardDTO, cardDTO, radarDTO } from '../testing/cardFixtures'

const view = (patch: Partial<RadarViewState['ticker']> = {}, sort?: RadarViewState['sort']): RadarViewState => ({
  ...DEFAULT_VIEW_STATE,
  ticker: { ...DEFAULT_VIEW_STATE.ticker, ...patch },
  sort: sort ?? DEFAULT_VIEW_STATE.sort,
})

describe('toIndicators: a server card as the Radar card components take it', () => {
  it('carries a Named card through, dated, under its Symbol', () => {
    const ind = toIndicators(cardDTO())

    expect(ind.symbol).toBe('ACME')
    expect(ind.name).toBe('Acme Corp')
    expect(ind.currentPrice).toBe(105.5)
    expect(ind.datedCloses).toEqual([{ date: '2019-03-05', close: 105.5 }])
    expect(ind.sma).toEqual({ sma5: 104, sma20: 101, sma50: 98, sma200: 90, structure: '0123', bullishScore: 10 })
    expect(ind.priceChanges).toEqual({ avgChange50d: 0.3, avgChangePct50d: 0.003, avgChange5d: 0.5, avgChangePct5d: 0.005 })
    expect(ind.linearRegression.lr50).toEqual({ slope: 0.25, slopePct: 0.0025, r2: 0.7 })
    expect(ind.rsi.series).toEqual([null, 55, 60, 64])
    expect(ind.rsi.latest).toBe(64)
    expect(ind.rsi.pivots.highs).toEqual([{ index: 10, rsi: 72, price: 104, date: '2019-03-01', sessionOffset: -2 }])
    expect(ind.rsi.divergence.bearish).toMatchObject({ touchCount: 2, strength: 'moderate', rsiSlope: -0.1, priceSlopePct: 0.002 })
    expect(ind.rsi.divergence.bearish?.pivots.map((p) => p.date)).toEqual(['2019-02-01', '2019-03-01'])
    expect(ind.error).toBeNull()
  })

  it('shows a Blind card under its alias, with no date anywhere: pivots go by sessions back', () => {
    const ind = toIndicators(blindCardDTO('Instrument 17'))

    expect(ind.symbol).toBe('Instrument 17')
    expect(ind.name).toBeNull()
    expect(ind.currentPrice).toBe(117.2)
    expect(ind.datedCloses).toEqual([])
    expect(ind.rsi.pivots.highs[0]).toMatchObject({ date: null, sessionOffset: -2 })
    expect(ind.rsi.divergence.bearish?.pivots.map(pivotDay)).toEqual(['21 sessions ago', '2 sessions ago'])
    expect(JSON.stringify(ind)).not.toMatch(/\d{4}-\d{2}-\d{2}/)
  })

  it("keeps an instrument card's Momentum Score, and none for the Benchmark's", () => {
    expect(toSimulatedCard(cardDTO()).momentum).toEqual({ r1m: 0.05, r3m: 0.1, r6m: 0.2, r1y: 0.3, score: 0.12 })
    expect(toSimulatedCard(cardDTO({ momentum: null })).momentum).toBeNull()
  })

  it("keeps an instrument card's Clean Momentum, and none for the Benchmark's", () => {
    expect(toSimulatedCard(cardDTO()).cleanMomentum).toEqual({
      fit1m: { trend: 0.04, r2: 0.5 },
      fit3m: { trend: 0.1, r2: 0.8 },
      fit6m: { trend: 0.2, r2: 0.9 },
      fit1y: { trend: 0.3, r2: 0.95 },
      score: 0.11,
    })
    expect(toSimulatedCard(cardDTO({ clean_momentum: null })).cleanMomentum).toBeNull()
  })

  it('keeps an errored card, priceless', () => {
    const ind = toIndicators(cardDTO({ last_close: null, error: 'Not enough history' }))
    expect(ind.currentPrice).toBeNull()
    expect(ind.datedCloses).toEqual([])
    expect(ind.error).toBe('Not enough history')
  })
})

describe('sessionsAgoLabel', () => {
  it('counts sessions back from the last close', () => {
    expect(sessionsAgoLabel(0)).toBe('last session')
    expect(sessionsAgoLabel(-1)).toBe('1 session ago')
    expect(sessionsAgoLabel(-12)).toBe('12 sessions ago')
  })
})

describe('mapSimulatedRadar', () => {
  it('maps a pending Radar to no cards', () => {
    expect(mapSimulatedRadar(radarDTO({ status: 'pending', instruments: [], benchmark: null }))).toEqual({
      status: 'pending',
      sessionsElapsed: 0,
    })
  })

  it('maps a ready Radar to its cards and its Benchmark card, by id', () => {
    const radar = mapSimulatedRadar(radarDTO())
    expect(radar.status).toBe('ready')
    if (radar.status !== 'ready') return
    expect(radar.date).toBe('2019-03-05')
    expect(radar.instruments.map((c) => c.id)).toEqual(['ACME'])
    expect(radar.instruments[0].lastClose).toEqual({ close: 105.5, date: '2019-03-05' })
    expect(radar.benchmark?.id).toBe('^GSPC')
    expect(radar.benchmark?.momentum).toBeNull()
    expect(radar.instruments[0].momentum?.score).toBe(0.12)
  })
})

describe('simulatedRadarRows: the Radar filters and sorts on simulated cards', () => {
  const cards = mapSimulatedRadar(
    radarDTO({
      date: null,
      instruments: [
        blindCardDTO('Instrument 3', { rsi: { ...blindCardDTO('x').rsi, latest: 80 } }),
        blindCardDTO('Instrument 12', {
          sma: { ...cardDTO().sma, structure: '4321' },
          momentum: { r1m: -0.1, r3m: -0.1, r6m: -0.1, r1y: -0.1, score: -0.1 },
          clean_momentum: { ...cardDTO().clean_momentum!, score: 0.5 },
        }),
        blindCardDTO('Instrument 7', { rsi: { ...blindCardDTO('x').rsi, latest: 25 } }),
      ],
    }),
  )
  const instruments = cards.status === 'ready' ? cards.instruments : []
  const ids = (v: RadarViewState) => simulatedRadarRows(instruments, v).map((c) => c.id)

  it('sorts by alias, never by the real Symbol, by default', () => {
    expect(ids(view())).toEqual(['Instrument 12', 'Instrument 3', 'Instrument 7'])
  })

  it('applies the card filters and sorts', () => {
    expect(ids(view({ structure: 'bullish' }))).toEqual(['Instrument 3', 'Instrument 7'])
    expect(ids(view({ momentum: 'negative' }))).toEqual(['Instrument 12'])
    expect(ids(view({ rsiZone: 'oversold' }))).toEqual(['Instrument 7'])
    expect(ids(view({}, { key: 'rsi', dir: 'desc' }))).toEqual(['Instrument 3', 'Instrument 12', 'Instrument 7'])
    expect(ids(view({}, { key: 'cleanMomentum', dir: 'asc' }))).toEqual(['Instrument 3', 'Instrument 7', 'Instrument 12'])
  })

  it('searches the aliases', () => {
    expect(ids(view({ search: 'instrument 1' }))).toEqual(['Instrument 12'])
    expect(ids(view({ search: 'acme' }))).toEqual([])
  })

  it('ignores a Preset’s trade settings, like the engine: trade filters pass everything, a trade sort is by Symbol', () => {
    const preset = mergeWithDefault({
      ticker: { activity: 'hasOpen' },
      trade: { status: 'open', pnlSign: 'winning' },
      sort: { key: 'biggestWinner', dir: 'desc' },
      flatView: true,
    })
    expect(ids(preset)).toEqual(['Instrument 12', 'Instrument 3', 'Instrument 7'])
  })
})
