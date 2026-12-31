import { fmtConviction } from '../../domain/conviction/format'
import { fmtVigorThreshold } from '../../domain/grade/grade'
import type { Agreement, Grade, GradeInput, Reading } from '../../domain/grade/types'
import { fmtPct } from '../portfolio/format'
import { gradeTitle, type GradeLabels } from './gradeColumn'
import { useAnchoredPopover } from './useAnchoredPopover'
import vigorStyles from './VigorCell.module.css'
import styles from './GradeCell.module.css'

const READING: Record<Reading, string> = { rising: '▲ rising', falling: '▼ falling', neutral: '● neutral' }
const AGREEMENT: Record<Agreement, string> = {
  rising: '▲ agree, rising',
  falling: '▼ agree, falling',
  disagree: 'disagree',
}

const signedPct = (v: number) => (v > 0 ? `+${fmtPct(v, 1)}` : fmtPct(v, 1))
const fmtVigor = (v: number) => (Number.isInteger(v) ? String(v) : v.toFixed(1))

function missingText(input: GradeInput, labels: GradeLabels): string {
  if (input === 'return') return `no ${labels.returnLabel} yet`
  if (input === 'vigor') return 'not scored'
  return 'none set'
}

/**
 * One row's Grade cell: the letter as a coloured chip (A green, B amber, C
 * red; — without all three inputs), with the breakdown on hover or focus:
 * each input, how it reads, the two pairs and the rule. While an input may
 * still be on its way (`loading`), a missing Grade shows an ellipsis.
 */
export function GradeCell({
  grade,
  labels,
  loading = false,
  className = '',
}: {
  grade: Grade
  labels: GradeLabels
  loading?: boolean
  className?: string
}) {
  const { anchorProps, popRef, pos } = useAnchoredPopover()
  const { letter, inputs, readings, pairs, threshold } = grade
  const text = letter ?? (loading ? '…' : '—')
  const row = (input: GradeInput, label: string, value: string | null, extra?: string) => {
    const reading = readings[input]
    return (
      <tr className={value === null ? vigorStyles.muted : undefined}>
        <td>{label}</td>
        <td className={vigorStyles.numCol}>{value ?? '—'}</td>
        <td>
          {value === null ? missingText(input, labels) : reading ? READING[reading] : 'no threshold'}
          {extra && <span className={vigorStyles.muted}> · {extra}</span>}
        </td>
      </tr>
    )
  }
  return (
    <td className={`${styles.cell} ${className}`}>
      <span
        {...anchorProps}
        className={`${styles.chip} ${letter ? styles[letter] : styles.none}`}
        tabIndex={0}
        aria-label={gradeTitle(grade, labels)}
      >
        {text}
        {pos && (
          <span ref={popRef} className={vigorStyles.popover} style={{ left: pos.left, top: pos.top }} role="tooltip">
            <span className={vigorStyles.popoverTitle}>{gradeTitle(grade, labels)}</span>
            <table className={vigorStyles.breakdown}>
              <thead>
                <tr>
                  <th>Input</th>
                  <th className={vigorStyles.numCol}>Value</th>
                  <th>Reads</th>
                </tr>
              </thead>
              <tbody>
                {row('return', `Return (${labels.returnLabel})`, inputs.return === null ? null : signedPct(inputs.return))}
                {row(
                  'vigor',
                  'Vigor',
                  inputs.vigor === null ? null : fmtVigor(inputs.vigor),
                  `vs ${fmtVigorThreshold(threshold, labels.averageOf)}`,
                )}
                {row('conviction', 'Conviction', inputs.conviction === null ? null : fmtConviction(inputs.conviction))}
              </tbody>
            </table>
            <table className={vigorStyles.breakdown}>
              <tbody>
                <tr>
                  <td>Return vs Vigor</td>
                  <td>{pairs.vigor ? AGREEMENT[pairs.vigor] : '—'}</td>
                </tr>
                <tr>
                  <td>Return vs Conviction</td>
                  <td>{pairs.conviction ? AGREEMENT[pairs.conviction] : '—'}</td>
                </tr>
              </tbody>
            </table>
            <span className={vigorStyles.muted}>
              A when both pairs agree rising, C when both agree falling, otherwise B. The return and Conviction read by
              their sign; Vigor against the threshold, neutral within its margin.
            </span>
          </span>
        )}
      </span>
    </td>
  )
}
