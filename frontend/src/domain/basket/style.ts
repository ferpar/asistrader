import type { BasketStyle } from './types'

/**
 * The "is one of" value standing for "no Style" (a Benchmark, or a Basket
 * without one), so the Style filter can select it: a row with no values
 * never matches a choice filter. Not a key a Style can have.
 */
export const NO_STYLE = 'none'

export const NO_STYLE_LABEL = 'No Style'

/** A Style as its hover reads: its driver, then its sensitivities. */
export function styleTitle(style: BasketStyle): string {
  return `Driver: ${style.driver}\nSensitivities: ${style.sensitivities.join(', ')}`
}
