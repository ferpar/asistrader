import type { ConvictionValue } from '../conviction/types'

/**
 * Grade (see GLOSSARY.md): A, B or C for a Holding or a Basket member, from
 * whether its return agrees in direction with its Vigor and with its
 * Conviction.
 */
export type GradeLetter = 'A' | 'B' | 'C'

/** How one input reads: above its threshold, below it, or in between. */
export type Reading = 'rising' | 'falling' | 'neutral'

/** A pair of inputs agreeing on a direction, or not. */
export type Agreement = 'rising' | 'falling' | 'disagree'

/** What a Vigor Threshold is centred on: Vigor 50, or the average Vigor of the Holdings or members. */
export type VigorThresholdBase = 'fixed50' | 'average'

/** A user's Vigor Threshold for one Portfolio or Basket. */
export interface VigorThreshold {
  base: VigorThresholdBase
  /** Widens the threshold into a neutral band: Vigor within ± margin reads neutral. 0..50. */
  margin: number
}

export const DEFAULT_VIGOR_THRESHOLD: VigorThreshold = { base: 'fixed50', margin: 0 }

/** A Vigor Threshold with its centre worked out for one table. */
export interface ResolvedVigorThreshold extends VigorThreshold {
  /** The Vigor the threshold is centred on; null for an average with no Vigor to average. */
  center: number | null
  /** How many Vigors the average is over (0 for a fixed threshold). */
  averagedOver: number
}

/** What a Grade is read from; null when not known. */
export interface GradeInputs {
  /** A fraction (0.05 = 5%): a Holding's Unrealized Gain, a Basket member's Momentum Score. */
  return: number | null
  vigor: number | null
  conviction: ConvictionValue | null
}

export type GradeInput = 'return' | 'vigor' | 'conviction'

export interface Grade {
  /** Null when an input (or the threshold's centre) is missing. */
  letter: GradeLetter | null
  inputs: GradeInputs
  /** Each input's reading; null when the input is missing. */
  readings: Record<GradeInput, Reading | null>
  /** Return vs Vigor and Return vs Conviction; null when either side is missing. */
  pairs: { vigor: Agreement | null; conviction: Agreement | null }
  /** The inputs that are missing, in column order. */
  missing: GradeInput[]
  threshold: ResolvedVigorThreshold
}

export interface GradeCounts {
  A: number
  B: number
  C: number
  /** Rows without a Grade. */
  none: number
}
