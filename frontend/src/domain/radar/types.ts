export interface SmaStructure {
  sma5: number | null
  sma20: number | null
  sma50: number | null
  sma200: number | null
  structure: string | null
  /**
   * Count of bullish-ordered pairs in [price, sma5, sma20, sma50, sma200]
   * (shorter period first). A pair is bullish when the earlier entry is
   * strictly greater than the later one — i.e. price above all SMAs, and
   * shorter SMAs above longer SMAs. Range 0..10. Null if any SMA is null.
   */
  bullishScore: number | null
}

/** One tick of the SMA proportion strip: the price (P) or an SMA. */
export interface SmaProportion {
  key: 'P' | '5' | '20' | '50' | '200'
  value: number
  /** 0-1 between the lowest and the highest tick; 0.5 when they are all equal. */
  position: number
}

export interface PriceChanges {
  avgChange50d: number | null
  avgChangePct50d: number | null
  avgChange5d: number | null
  avgChangePct5d: number | null
}

export interface DatedClose {
  date: string
  /** Raw close: what traded that day. Drives SMA, LR, RSI and price displays. */
  close: number
  /**
   * Split/dividend-adjusted close, used only for the Momentum Score and Clean
   * Momentum (ADR 0002).
   * Null/absent where the backend hasn't filled it yet.
   */
  adjClose?: number | null
}

/**
 * Momentum Score: 0.35·r1M + 0.30·r3M + 0.20·r6M + 0.15·r1Y, where rN is the
 * adjusted-close return over the last 21/63/126/252 trading days, as fractions
 * (0.05 = +5%). Each return is null when its window isn't covered; the score is
 * null unless all four are present.
 */
export interface MomentumScore {
  r1m: number | null
  r3m: number | null
  r6m: number | null
  r1y: number | null
  score: number | null
}

/** One window of Clean Momentum: the least-squares line through the log of its adjusted closes. */
export interface CleanFit {
  /** What the line gained over the window: exp(slope × sessions) − 1, a fraction. */
  trend: number | null
  /** How closely the closes follow the line, 0 to 1; null on a flat window, which has no fit. */
  r2: number | null
}

/**
 * Clean Momentum: 0.35·1M + 0.30·3M + 0.20·6M + 0.15·1Y, the Momentum Score's
 * windows (21/63/126/252 sessions) and weights, on each window's fitted trend
 * times its R² instead of its return, so a steady climb scores above a sudden
 * jump. A fraction, but a ranking score, not a return. A flat window counts 0.
 * A window's fit is null when it isn't covered or misses an adjusted close; the
 * score is null unless all four are present.
 */
export interface CleanMomentum {
  fit1m: CleanFit
  fit3m: CleanFit
  fit6m: CleanFit
  fit1y: CleanFit
  score: number | null
}

export interface LinearRegressionResult {
  slope: number | null
  slopePct: number | null
  r2: number | null
}

export interface LinearRegressionStructure {
  lr20: LinearRegressionResult
  lr50: LinearRegressionResult
  lr200: LinearRegressionResult
}

export interface RsiPivot {
  index: number
  /** YYYY-MM-DD; null on a Blind Simulation's card, which hides dates (see `sessionOffset`). */
  date: string | null
  rsi: number
  /** The close at the pivot; null when the server serves none (a Simulation's card). */
  price: number | null
  /** On a Simulation's card: sessions back from its last close (≤ 0). */
  sessionOffset?: number
}

export type DivergenceStrength = 'weak' | 'moderate' | 'strong'

export interface DivergenceSignal {
  /** Pivots on the trendline, chronological: from-pivot, touches, then `pf`. */
  pivots: RsiPivot[]
  rsiSlope: number
  priceSlopePct: number
  touchCount: number
  strength: DivergenceStrength
}

export interface RsiIndicator {
  series: (number | null)[]
  latest: number | null
  pivots: { highs: RsiPivot[]; lows: RsiPivot[] }
  divergence: {
    bearish: DivergenceSignal | null
    bullish: DivergenceSignal | null
  }
}

export interface TickerIndicators {
  symbol: string
  name: string | null
  /** The Last Close: the close of the newest stored (finished) session; `lastClose(datedCloses)` gives it with its date. */
  currentPrice: number | null
  sma: SmaStructure
  priceChanges: PriceChanges
  linearRegression: LinearRegressionStructure
  rsi: RsiIndicator
  momentum: MomentumScore
  cleanMomentum: CleanMomentum
  datedCloses: DatedClose[]
  error: string | null
}

/** A saved, named radar view configuration owned by the current user. */
export interface RadarPreset {
  id: number
  name: string
  config: import('./filterSort').RadarPresetConfig
  createdAt: string
  updatedAt: string
}
