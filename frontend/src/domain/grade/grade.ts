import type {
  Agreement,
  Grade,
  GradeCounts,
  GradeInput,
  GradeInputs,
  GradeLetter,
  Reading,
  ResolvedVigorThreshold,
  VigorThreshold,
} from './types'

/**
 * The Grade rule (see GLOSSARY.md). Each input reads rising, falling or
 * neutral: the return and the Conviction by their sign, the Vigor against the
 * Vigor Threshold's centre ± margin (the band in between is neutral). Return
 * and Vigor agreeing, and Return and Conviction agreeing, both upward give an
 * A; both downward a C (a candidate to exit); anything else a B (on watch).
 * Any missing input gives no Grade, never a silent B.
 */

export const FIXED_VIGOR_CENTER = 50

/**
 * Work out a Vigor Threshold's centre for one table. `scores` are the Vigors
 * of all the Portfolio's current Holdings (or the Basket's members), whatever
 * the table shows; those without a Vigor are left out of the average.
 */
export function resolveVigorThreshold(
  threshold: VigorThreshold,
  scores: readonly (number | null | undefined)[],
): ResolvedVigorThreshold {
  if (threshold.base === 'fixed50') return { ...threshold, center: FIXED_VIGOR_CENTER, averagedOver: 0 }
  const known = scores.filter((s): s is number => typeof s === 'number' && Number.isFinite(s))
  const center = known.length === 0 ? null : known.reduce((sum, s) => sum + s, 0) / known.length
  return { ...threshold, center, averagedOver: known.length }
}

const bySign = (value: number): Reading => (value > 0 ? 'rising' : value < 0 ? 'falling' : 'neutral')

function readVigor(score: number, threshold: ResolvedVigorThreshold): Reading | null {
  if (threshold.center === null) return null
  if (score > threshold.center + threshold.margin) return 'rising'
  if (score < threshold.center - threshold.margin) return 'falling'
  return 'neutral'
}

function agreement(a: Reading | null, b: Reading | null): Agreement | null {
  if (a === null || b === null) return null
  if (a === 'rising' && b === 'rising') return 'rising'
  if (a === 'falling' && b === 'falling') return 'falling'
  return 'disagree'
}

export function gradeOf(inputs: GradeInputs, threshold: ResolvedVigorThreshold): Grade {
  const readings: Record<GradeInput, Reading | null> = {
    return: inputs.return === null ? null : bySign(inputs.return),
    vigor: inputs.vigor === null ? null : readVigor(inputs.vigor, threshold),
    conviction: inputs.conviction === null ? null : bySign(inputs.conviction),
  }
  const missing = (['return', 'vigor', 'conviction'] as const).filter((k) => inputs[k] === null)
  const pairs = {
    vigor: agreement(readings.return, readings.vigor),
    conviction: agreement(readings.return, readings.conviction),
  }
  let letter: GradeLetter | null = null
  if (pairs.vigor !== null && pairs.conviction !== null) {
    if (pairs.vigor === 'rising' && pairs.conviction === 'rising') letter = 'A'
    else if (pairs.vigor === 'falling' && pairs.conviction === 'falling') letter = 'C'
    else letter = 'B'
  }
  return { letter, inputs, readings, pairs, missing, threshold }
}

const RANK: Record<GradeLetter, number> = { A: 3, B: 2, C: 1 }

/** Sorts A above B above C; no Grade sorts as empty (last). */
export function gradeSortValue(grade: Grade | null): number | null {
  return grade?.letter ? RANK[grade.letter] : null
}

export function gradeCounts(grades: readonly (Grade | null)[]): GradeCounts {
  const counts: GradeCounts = { A: 0, B: 0, C: 0, none: 0 }
  for (const grade of grades) {
    if (grade?.letter) counts[grade.letter] += 1
    else counts.none += 1
  }
  return counts
}

/** "3 A · 8 B · 2 C · 1 —", leaving out the — when every row has a Grade. */
export function fmtGradeCounts(counts: GradeCounts): string {
  const parts = [`${counts.A} A`, `${counts.B} B`, `${counts.C} C`]
  if (counts.none > 0) parts.push(`${counts.none} —`)
  return parts.join(' · ')
}

/** "50 ± 5", "Holdings' average 47.3 ± 5", or without the ± when the margin is 0. */
export function fmtVigorThreshold(threshold: ResolvedVigorThreshold, averageOf: string): string {
  const margin = threshold.margin > 0 ? ` ± ${Number(threshold.margin.toFixed(1))}` : ''
  if (threshold.base === 'fixed50') return `${FIXED_VIGOR_CENTER}${margin}`
  if (threshold.center === null) return `${averageOf} average (no Vigor yet)${margin}`
  return `${averageOf} average ${threshold.center.toFixed(1)}${margin}`
}
