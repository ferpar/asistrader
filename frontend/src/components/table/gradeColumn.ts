import type { Grade, GradeLetter } from '../../domain/grade/types'
import { gradeSortValue } from '../../domain/grade/grade'
import type { ChoiceField } from './rowFilters'

/**
 * The Grade column shared by the Holdings and Basket members tables (see
 * GLOSSARY.md): A, B or C from whether the row's return agrees in direction
 * with its Vigor and with its Conviction. Its key is both the sort key and
 * the "is one of" filter's key.
 */

export const GRADE_KEY = 'grade'
export const GRADE_LABEL = 'Grade'
export const GRADE_TITLE =
  'Grade: A when the return agrees with both Vigor and Conviction upward, C when with both downward (a candidate to exit), otherwise B (on watch); — without all three. Sorts A, B, C. Hover a value for its breakdown, the ⚙ for the Vigor Threshold'

export const GRADE_MEANING: Record<GradeLetter, string> = {
  A: 'the return agrees upward with Vigor and Conviction',
  B: 'on watch',
  C: 'a candidate to exit',
}

const NONE = 'none'

export { gradeSortValue }

/** The Grade as an "is one of" filter: A, B, C or no Grade. */
export function gradeChoiceField<R>(gradeOf: (row: R) => Grade | null): ChoiceField<R> {
  return {
    key: GRADE_KEY,
    label: GRADE_LABEL,
    values: (row) => [gradeOf(row)?.letter ?? NONE],
    labelOf: (value) => (value === NONE ? 'No Grade' : value),
  }
}
