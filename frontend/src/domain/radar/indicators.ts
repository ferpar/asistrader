import type {
  SmaStructure,
  SmaProportion,
  PriceChanges,
  DatedClose,
  LinearRegressionResult,
  LinearRegressionStructure,
  RsiPivot,
  RsiIndicator,
  DivergenceSignal,
  DivergenceStrength,
  MomentumScore,
  CleanFit,
  CleanMomentum,
} from './types'

const EMPTY_LR_RESULT: LinearRegressionResult = { slope: null, slopePct: null, r2: null }

export function computeSma(closes: number[], period: number): number | null {
  if (closes.length < period) return null
  const slice = closes.slice(-period)
  let sum = 0
  for (const c of slice) sum += c
  return sum / period
}

export function computeSmaStructure(closes: number[], currentPrice: number): SmaStructure {
  const sma5 = computeSma(closes, 5)
  const sma20 = computeSma(closes, 20)
  const sma50 = computeSma(closes, 50)
  const sma200 = computeSma(closes, 200)

  let structure: string | null = null
  let bullishScore: number | null = null
  if (sma5 !== null && sma20 !== null && sma50 !== null && sma200 !== null) {
    const items: [number, string][] = [
      [currentPrice, '0'],
      [sma5, '1'],
      [sma20, '2'],
      [sma50, '3'],
      [sma200, '4'],
    ]
    items.sort((a, b) => b[0] - a[0])
    structure = items.map(([, label]) => label).join('')

    // Concordance: pairs in shortest→longest order where earlier > later.
    const ordered = [currentPrice, sma5, sma20, sma50, sma200]
    let score = 0
    for (let i = 0; i < ordered.length; i++) {
      for (let j = i + 1; j < ordered.length; j++) {
        if (ordered[i] > ordered[j]) score++
      }
    }
    bullishScore = score
  }

  return { sma5, sma20, sma50, sma200, structure, bullishScore }
}

/**
 * The SMA proportion strip's ticks, price first: the price and each SMA there
 * is, positioned 0-1 on the [min, max] of them. Empty with fewer than two
 * (the strip isn't drawn).
 */
export function computeSmaProportions(
  price: number | null,
  sma: Pick<SmaStructure, 'sma5' | 'sma20' | 'sma50' | 'sma200'>,
): SmaProportion[] {
  const present: [SmaProportion['key'], number | null][] = [
    ['P', price],
    ['5', sma.sma5],
    ['20', sma.sma20],
    ['50', sma.sma50],
    ['200', sma.sma200],
  ]
  const entries = present.filter((e): e is [SmaProportion['key'], number] => e[1] !== null)
  if (entries.length < 2) return []

  let min = entries[0][1]
  let max = entries[0][1]
  for (const [, v] of entries) {
    if (v < min) min = v
    if (v > max) max = v
  }
  const span = max - min
  return entries.map(([key, value]) => ({ key, value, position: span === 0 ? 0.5 : (value - min) / span }))
}

/**
 * Average signed daily change over the last `sessions` sessions (the last
 * `sessions + 1` closes, or all of them when fewer), absolute and relative.
 * Both null with fewer than two closes. Days after a zero close are skipped.
 */
export function computeAvgChange(
  closes: number[],
  sessions: number,
): { abs: number | null; pct: number | null } {
  const start = Math.max(0, closes.length - sessions - 1)
  const slice = closes.slice(start)
  if (slice.length < 2) return { abs: null, pct: null }

  let sumAbs = 0
  let sumPct = 0
  let count = 0
  for (let i = 1; i < slice.length; i++) {
    const prev = slice[i - 1]
    if (prev === 0) continue
    sumAbs += slice[i] - prev
    sumPct += (slice[i] - prev) / prev
    count++
  }
  if (count === 0) return { abs: null, pct: null }
  return { abs: sumAbs / count, pct: sumPct / count }
}

export function computePriceChanges(closes: number[]): PriceChanges {
  const result: PriceChanges = {
    avgChange50d: null,
    avgChangePct50d: null,
    avgChange5d: null,
    avgChangePct5d: null,
  }

  if (closes.length < 2) return result

  const d50 = computeAvgChange(closes, 50)
  result.avgChange50d = d50.abs
  result.avgChangePct50d = d50.pct

  const d5 = computeAvgChange(closes, 5)
  result.avgChange5d = d5.abs
  result.avgChangePct5d = d5.pct

  return result
}

export function computePriceChangesAsOf(
  datedCloses: DatedClose[],
  asOfDate: string,
): PriceChanges {
  const asOfKey = asOfDate.slice(0, 10)
  let lastIdx = -1
  for (let i = 0; i < datedCloses.length; i++) {
    if (datedCloses[i].date.slice(0, 10) <= asOfKey) lastIdx = i
    else break
  }
  if (lastIdx < 1) {
    return { avgChange50d: null, avgChangePct50d: null, avgChange5d: null, avgChangePct5d: null }
  }
  const sliced = datedCloses.slice(0, lastIdx + 1).map((r) => r.close)
  return computePriceChanges(sliced)
}

export function computeLinearRegression(closes: number[], period: number): LinearRegressionResult {
  if (period < 2 || closes.length < period) return { ...EMPTY_LR_RESULT }
  const slice = closes.slice(-period)
  const n = slice.length

  let sumY = 0
  for (const y of slice) sumY += y
  const meanY = sumY / n
  const meanX = (n - 1) / 2

  let num = 0
  let denX = 0
  for (let i = 0; i < n; i++) {
    const dx = i - meanX
    num += dx * (slice[i] - meanY)
    denX += dx * dx
  }
  if (denX === 0) return { ...EMPTY_LR_RESULT }

  const slope = num / denX
  const intercept = meanY - slope * meanX

  let ssRes = 0
  let ssTot = 0
  for (let i = 0; i < n; i++) {
    const yHat = intercept + slope * i
    const dy = slice[i] - meanY
    ssRes += (slice[i] - yHat) ** 2
    ssTot += dy * dy
  }

  const slopePct = meanY === 0 ? null : slope / meanY
  const r2 = ssTot === 0 ? null : 1 - ssRes / ssTot
  return { slope, slopePct, r2 }
}

export function computeLinearRegressionStructure(closes: number[]): LinearRegressionStructure {
  return {
    lr20: computeLinearRegression(closes, 20),
    lr50: computeLinearRegression(closes, 50),
    lr200: computeLinearRegression(closes, 200),
  }
}

/** Calendar days used to annualize a per-bar (daily) regression slope. */
export const TIR_ANNUALIZATION_DAYS = 365

/**
 * Annualized TIR: scales a per-bar slope percentage up to a yearly rate by
 * multiplying the daily fractional change by {@link TIR_ANNUALIZATION_DAYS}.
 * Returns a fraction (1 = 100%), or null when the slope % is unavailable.
 */
export function annualizedTir(slopePct: number | null): number | null {
  return slopePct === null ? null : slopePct * TIR_ANNUALIZATION_DAYS
}

// --- RSI -------------------------------------------------------------------

const RSI_PERIOD = 14
const RSI_PIVOT_WIDTH = 5
const RSI_TOUCH_TOLERANCE = 2 // RSI points; absolute, since RSI is bounded 0-100

// Overbought / oversold thresholds — shared by the filter, card tint, and sparkline.
export const RSI_OVERBOUGHT = 70
export const RSI_OVERSOLD = 30

function rsiFromAverages(avgGain: number, avgLoss: number): number {
  if (avgLoss === 0) return avgGain === 0 ? 50 : 100
  if (avgGain === 0) return 0
  return 100 - 100 / (1 + avgGain / avgLoss)
}

/**
 * Wilder-smoothed RSI, aligned index-for-index with `closes`.
 * Entries before the smoothing seed has formed are `null`.
 */
export function computeRsiSeries(closes: number[], period = RSI_PERIOD): (number | null)[] {
  const n = closes.length
  const out: (number | null)[] = new Array(n).fill(null)
  if (period < 1 || n < period + 1) return out

  // Seed: simple average of the first `period` close-to-close changes.
  let gainSum = 0
  let lossSum = 0
  for (let i = 1; i <= period; i++) {
    const ch = closes[i] - closes[i - 1]
    if (ch >= 0) gainSum += ch
    else lossSum -= ch
  }
  let avgGain = gainSum / period
  let avgLoss = lossSum / period
  out[period] = rsiFromAverages(avgGain, avgLoss)

  // Wilder smoothing forward: each average decays the prior one.
  for (let i = period + 1; i < n; i++) {
    const ch = closes[i] - closes[i - 1]
    const gain = ch > 0 ? ch : 0
    const loss = ch < 0 ? -ch : 0
    avgGain = (avgGain * (period - 1) + gain) / period
    avgLoss = (avgLoss * (period - 1) + loss) / period
    out[i] = rsiFromAverages(avgGain, avgLoss)
  }
  return out
}

/**
 * Confirmed swing pivots on the RSI series. A swing high at `i` strictly
 * exceeds the `w` values on each side; lows mirror it. `price` is the local
 * close extreme within ±w (max near a high, min near a low).
 */
export function findRsiPivots(
  series: (number | null)[],
  datedCloses: DatedClose[],
  w = RSI_PIVOT_WIDTH,
): { highs: RsiPivot[]; lows: RsiPivot[] } {
  const highs: RsiPivot[] = []
  const lows: RsiPivot[] = []
  const n = Math.min(series.length, datedCloses.length)

  for (let i = w; i < n - w; i++) {
    const v = series[i]
    if (v === null) continue
    let isHigh = true
    let isLow = true
    for (let j = i - w; j <= i + w; j++) {
      if (j === i) continue
      const o = series[j]
      if (o === null) { isHigh = false; isLow = false; break }
      if (o >= v) isHigh = false
      if (o <= v) isLow = false
    }
    if (!isHigh && !isLow) continue

    let extreme = datedCloses[i].close
    for (let j = i - w; j <= i + w; j++) {
      const c = datedCloses[j].close
      if (isHigh) extreme = Math.max(extreme, c)
      else extreme = Math.min(extreme, c)
    }
    const pivot: RsiPivot = { index: i, date: datedCloses[i].date, rsi: v, price: extreme }
    if (isHigh) highs.push(pivot)
    else lows.push(pivot)
  }
  return { highs, lows }
}

/**
 * Detects a divergence by joining the latest pivot `pf` to its hull
 * predecessor — for highs the earlier pivot with the minimum slope-to-`pf`,
 * for lows the maximum. That edge is the unique trendline to `pf` that no
 * other pivot crosses. A signal fires only when RSI and price disagree.
 */
export function detectDivergenceLine(
  pivots: RsiPivot[],
  isHigh: boolean,
  touchTol = RSI_TOUCH_TOLERANCE,
): DivergenceSignal | null {
  if (pivots.length < 2) return null
  const pf = pivots[pivots.length - 1]
  const earlier = pivots.slice(0, -1)

  let from = earlier[0]
  let rsiSlope = (pf.rsi - from.rsi) / (pf.index - from.index)
  for (let i = 1; i < earlier.length; i++) {
    const k = earlier[i]
    const s = (pf.rsi - k.rsi) / (pf.index - k.index)
    if (isHigh ? s < rsiSlope : s > rsiSlope) {
      rsiSlope = s
      from = k
    }
  }

  // RSI momentum must run counter to the trade direction.
  if (isHigh ? rsiSlope >= 0 : rsiSlope <= 0) return null

  // Price must confirm: higher high for bearish, lower low for bullish.
  if (pf.price === null || from.price === null) return null
  const priceMove = pf.price - from.price
  if (isHigh ? priceMove <= 0 : priceMove >= 0) return null
  if (from.price === 0) return null

  const span = pf.index - from.index
  const priceSlopePct = priceMove / from.price / span

  // Confidence: intermediate pivots hugging the trendline.
  const touching: RsiPivot[] = []
  for (const p of earlier) {
    if (p.index <= from.index || p.index >= pf.index) continue
    const lineRsi = from.rsi + rsiSlope * (p.index - from.index)
    const gap = isHigh ? lineRsi - p.rsi : p.rsi - lineRsi
    if (gap >= -1e-6 && gap <= touchTol) touching.push(p)
  }
  const linePivots = [from, ...touching, pf]
  const touchCount = linePivots.length
  const strength: DivergenceStrength =
    touchCount >= 4 ? 'strong' : touchCount === 3 ? 'moderate' : 'weak'

  return { pivots: linePivots, rsiSlope, priceSlopePct, touchCount, strength }
}

export function computeRsi(datedCloses: DatedClose[]): RsiIndicator {
  const closes = datedCloses.map((d) => d.close)
  const series = computeRsiSeries(closes)

  let latest: number | null = null
  for (let i = series.length - 1; i >= 0; i--) {
    if (series[i] !== null) {
      latest = series[i]
      break
    }
  }

  const { highs, lows } = findRsiPivots(series, datedCloses)
  return {
    series,
    latest,
    pivots: { highs, lows },
    divergence: {
      bearish: detectDivergenceLine(highs, true),
      bullish: detectDivergenceLine(lows, false),
    },
  }
}

/** Trading-day windows and weights of the Momentum Score's 1M/3M/6M/1Y returns. */
const MOMENTUM_WINDOWS = { r1m: 21, r3m: 63, r6m: 126, r1y: 252 } as const
const MOMENTUM_WEIGHTS = { r1m: 0.35, r3m: 0.3, r6m: 0.2, r1y: 0.15 } as const

/**
 * Momentum Score over a trading-day-indexed series of adjusted closes (oldest
 * first). rN = adj[last] / adj[last − N] − 1; null when that point is missing,
 * null or zero. The score needs all four returns.
 */
export function computeMomentum(adjCloses: (number | null | undefined)[]): MomentumScore {
  const last = adjCloses.length - 1
  const latest = last >= 0 ? adjCloses[last] : null
  const ret = (n: number): number | null => {
    if (latest == null || last - n < 0) return null
    const past = adjCloses[last - n]
    if (past == null || past === 0) return null
    return latest / past - 1
  }
  const r1m = ret(MOMENTUM_WINDOWS.r1m)
  const r3m = ret(MOMENTUM_WINDOWS.r3m)
  const r6m = ret(MOMENTUM_WINDOWS.r6m)
  const r1y = ret(MOMENTUM_WINDOWS.r1y)
  const score =
    r1m === null || r3m === null || r6m === null || r1y === null
      ? null
      : MOMENTUM_WEIGHTS.r1m * r1m +
        MOMENTUM_WEIGHTS.r3m * r3m +
        MOMENTUM_WEIGHTS.r6m * r6m +
        MOMENTUM_WEIGHTS.r1y * r1y
  return { r1m, r3m, r6m, r1y, score }
}

const NO_FIT: CleanFit = { trend: null, r2: null }

/**
 * The least-squares line through the log of the last `sessions` adjusted
 * closes. No fit when there are too few, or any is missing or not positive.
 * A flat window (all its closes equal, or too close to tell apart) has no
 * trend, and no R² to give.
 */
function cleanFit(adjCloses: (number | null | undefined)[], sessions: number): CleanFit {
  if (adjCloses.length < sessions) return { ...NO_FIT }
  const logs: number[] = []
  let flat = true
  const window = adjCloses.slice(-sessions)
  for (const close of window) {
    if (close == null || !(close > 0)) return { ...NO_FIT }
    if (close !== window[0]) flat = false
    logs.push(Math.log(close))
  }
  if (flat) return { trend: 0, r2: null }

  let sumY = 0
  for (const y of logs) sumY += y
  const meanY = sumY / sessions
  const meanX = (sessions - 1) / 2
  let num = 0
  let denX = 0
  let ssTot = 0
  for (let i = 0; i < sessions; i++) {
    const dx = i - meanX
    const dy = logs[i] - meanY
    num += dx * dy
    denX += dx * dx
    ssTot += dy * dy
  }
  if (ssTot === 0) return { trend: 0, r2: null }
  return { trend: Math.exp((num / denX) * sessions) - 1, r2: (num * num) / (denX * ssTot) }
}

/**
 * Clean Momentum over a trading-day-indexed series of adjusted closes (oldest
 * first): the Momentum Score's windows and weights on each window's fitted
 * trend times its R². It equals the Momentum Score on a perfectly steady
 * series. The score needs all four fits.
 */
export function computeCleanMomentum(adjCloses: (number | null | undefined)[]): CleanMomentum {
  const fit1m = cleanFit(adjCloses, MOMENTUM_WINDOWS.r1m)
  const fit3m = cleanFit(adjCloses, MOMENTUM_WINDOWS.r3m)
  const fit6m = cleanFit(adjCloses, MOMENTUM_WINDOWS.r6m)
  const fit1y = cleanFit(adjCloses, MOMENTUM_WINDOWS.r1y)
  const clean = ({ trend, r2 }: CleanFit): number | null => (trend === null ? null : trend * (r2 ?? 0))
  const c1m = clean(fit1m)
  const c3m = clean(fit3m)
  const c6m = clean(fit6m)
  const c1y = clean(fit1y)
  const score =
    c1m === null || c3m === null || c6m === null || c1y === null
      ? null
      : MOMENTUM_WEIGHTS.r1m * c1m +
        MOMENTUM_WEIGHTS.r3m * c3m +
        MOMENTUM_WEIGHTS.r6m * c6m +
        MOMENTUM_WEIGHTS.r1y * c1y
  return { fit1m, fit3m, fit6m, fit1y, score }
}
