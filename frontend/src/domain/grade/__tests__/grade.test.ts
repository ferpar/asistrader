import { describe, expect, it } from 'vitest'
import {
  fmtGradeCounts,
  fmtVigorThreshold,
  gradeCounts,
  gradeOf,
  gradeSortValue,
  resolveVigorThreshold,
} from '../grade'
import type { ConvictionValue } from '../../conviction/types'
import type { GradeLetter } from '../types'

const fixed = (margin = 0) => resolveVigorThreshold({ base: 'fixed50', margin }, [])

describe('gradeOf', () => {
  // The source spreadsheet's rows, graded under the settled rules (50 ± 0,
  // Conviction symmetric at 0). The five that moved from C to B did so
  // because the sheet counted Conviction +1 (and 0) as bearish on a loser.
  const SHEET: [string, number, number, ConvictionValue, GradeLetter][] = [
    ['SNDK', 36, -50, 1, 'B'],
    ['INTC', 32, -47, 1, 'B'],
    ['SGM.SG', 55, -26, 2, 'B'],
    ['ABBN.SW', 43, -20, 1, 'B'],
    ['GLEN.L', 35, -15, 1, 'B'],
    ['1ENR.MI', 48, -13, 0, 'B'],
    ['AMD', 58, -11, 1, 'B'],
    ['MU', 57, -5, 2, 'B'],
    ['NVDA', 31, -4, -2, 'C'],
    ['MGT.PA', 48, 18, 0, 'B'],
    ['KEYS', 59, 24, 1, 'A'],
    ['WTEC.SW', 37, 29, 1, 'B'],
    ['BBVA.MC', 38, 32, 0, 'B'],
    ['GDX.L', 45, 41, -1, 'B'],
    ['GOOGL', 39, 42, -1, 'B'],
    ['TRE.MC', 68, 56, 0, 'B'],
    ['IDR.MC', 70, 108, 1, 'A'],
    ['PANW', 83, 110, 2, 'A'],
    ['MRNA', 69, 411, 2, 'A'],
  ]

  it.each(SHEET)('grades %s (Vigor %d, return %d%%, Conviction %d) %s', (_, vigor, pct, conviction, letter) => {
    expect(gradeOf({ return: pct / 100, vigor, conviction }, fixed()).letter).toBe(letter)
  })

  it('gives the sheet the same Grades against its own average Vigor', () => {
    const average = resolveVigorThreshold({ base: 'average', margin: 0 }, SHEET.map(([, v]) => v))
    for (const [, vigor, pct, conviction, letter] of SHEET) {
      expect(gradeOf({ return: pct / 100, vigor, conviction }, average).letter).toBe(letter)
    }
  })

  it('is a B, not a C, when the return rises against falling Vigor and Conviction', () => {
    const grade = gradeOf({ return: 0.42, vigor: 39, conviction: -1 }, fixed())
    expect(grade.letter).toBe('B')
    expect(grade.pairs).toEqual({ vigor: 'disagree', conviction: 'disagree' })
  })

  it('reads each input and both pairs', () => {
    const grade = gradeOf({ return: -0.04, vigor: 31, conviction: -2 }, fixed())
    expect(grade.readings).toEqual({ return: 'falling', vigor: 'falling', conviction: 'falling' })
    expect(grade.pairs).toEqual({ vigor: 'falling', conviction: 'falling' })
    expect(grade.missing).toEqual([])
  })

  it('reads a zero return and a zero Conviction as neutral, so a B', () => {
    expect(gradeOf({ return: 0, vigor: 80, conviction: 2 }, fixed()).letter).toBe('B')
    expect(gradeOf({ return: 0.1, vigor: 80, conviction: 0 }, fixed()).readings.conviction).toBe('neutral')
  })

  it('reads Vigor inside the margin as neutral and beyond it by side', () => {
    const band = fixed(5)
    const at = (vigor: number) => gradeOf({ return: 0.1, vigor, conviction: 1 }, band)
    expect(at(55).readings.vigor).toBe('neutral')
    expect(at(45).readings.vigor).toBe('neutral')
    expect(at(55.1).letter).toBe('A')
    expect(at(44.9).readings.vigor).toBe('falling')
    expect(at(50).letter).toBe('B')
  })

  it('reads Vigor exactly at the centre as neutral', () => {
    expect(gradeOf({ return: 0.1, vigor: 50, conviction: 1 }, fixed()).readings.vigor).toBe('neutral')
  })

  it.each([
    [{ return: null, vigor: 60, conviction: 1 }, ['return']],
    [{ return: 0.1, vigor: null, conviction: 1 }, ['vigor']],
    [{ return: 0.1, vigor: 60, conviction: null }, ['conviction']],
    [{ return: null, vigor: null, conviction: null }, ['return', 'vigor', 'conviction']],
  ] as const)('has no Grade with a missing input %#', (inputs, missing) => {
    const grade = gradeOf(inputs, fixed())
    expect(grade.letter).toBeNull()
    expect(grade.missing).toEqual(missing)
  })

  it('has no Grade when the average has no Vigor to average', () => {
    const empty = resolveVigorThreshold({ base: 'average', margin: 0 }, [null, undefined])
    expect(empty.center).toBeNull()
    const grade = gradeOf({ return: 0.1, vigor: 60, conviction: 1 }, empty)
    expect(grade.letter).toBeNull()
    expect(grade.readings.vigor).toBeNull()
    expect(grade.missing).toEqual([])
  })
})

describe('resolveVigorThreshold', () => {
  it('centres a fixed threshold on 50', () => {
    expect(resolveVigorThreshold({ base: 'fixed50', margin: 3 }, [10, 20])).toEqual({
      base: 'fixed50',
      margin: 3,
      center: 50,
      averagedOver: 0,
    })
  })

  it('averages the known Vigors, leaving out the missing ones', () => {
    const t = resolveVigorThreshold({ base: 'average', margin: 0 }, [40, null, 60, undefined, 50])
    expect(t.center).toBe(50)
    expect(t.averagedOver).toBe(3)
  })
})

describe('gradeSortValue and counts', () => {
  const g = (letter: 'A' | 'B' | 'C' | null) =>
    gradeOf(
      letter === null
        ? { return: null, vigor: 60, conviction: 1 }
        : letter === 'A'
          ? { return: 0.1, vigor: 60, conviction: 1 }
          : letter === 'C'
            ? { return: -0.1, vigor: 40, conviction: -1 }
            : { return: 0.1, vigor: 40, conviction: 1 },
      fixed(),
    )

  it('sorts A > B > C, no Grade empty', () => {
    expect([g('A'), g('B'), g('C'), g(null)].map(gradeSortValue)).toEqual([3, 2, 1, null])
  })

  it('counts and formats', () => {
    const counts = gradeCounts([g('A'), g('B'), g('B'), g('C'), g(null), null])
    expect(counts).toEqual({ A: 1, B: 2, C: 1, none: 2 })
    expect(fmtGradeCounts(counts)).toBe('1 A · 2 B · 1 C · 2 —')
    expect(fmtGradeCounts({ A: 1, B: 0, C: 0, none: 0 })).toBe('1 A · 0 B · 0 C')
  })
})

describe('fmtVigorThreshold', () => {
  it('reads each base', () => {
    expect(fmtVigorThreshold(fixed(), 'Holdings’')).toBe('50')
    expect(fmtVigorThreshold(fixed(5), 'Holdings’')).toBe('50 ± 5')
    expect(fmtVigorThreshold(resolveVigorThreshold({ base: 'average', margin: 2.5 }, [47, 47.6]), 'Holdings’')).toBe(
      'Holdings’ average 47.3 ± 2.5',
    )
  })
})
