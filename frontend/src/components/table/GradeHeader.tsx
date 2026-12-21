import { useEffect, useState } from 'react'
import { HelpTooltip } from '../HelpTooltip'
import { fmtGradeCounts, fmtVigorThreshold, FIXED_VIGOR_CENTER } from '../../domain/grade/grade'
import type { GradeCounts, ResolvedVigorThreshold, VigorThreshold } from '../../domain/grade/types'
import type { GradeLabels } from './GradeCell'
import { GRADE_KEY, GRADE_LABEL, GRADE_TITLE } from './gradeColumn'
import { SortableTh, type SortCtl } from './SortableTh'
import styles from './GradeHeader.module.css'

/** The Vigor Threshold a table's Grades use, and how to change it. */
export interface GradeSetting {
  threshold: VigorThreshold
  onChange: (threshold: VigorThreshold) => void
  saving?: boolean
  error?: string | null
}

const MAX_MARGIN = 50

/**
 * The Grade column's sortable header, with a ⚙ opening (on hover; pinned on
 * click) the rule, the Vigor Threshold in use with the controls to change it
 * (when the table has a `setting`), and the Grades counted over all the
 * Portfolio's Holdings or the Basket's members.
 */
export function GradeHeader<K extends string>({
  sort,
  threshold,
  counts,
  labels,
  setting,
  className,
}: {
  sort: SortCtl<K | typeof GRADE_KEY>
  threshold: ResolvedVigorThreshold
  counts: GradeCounts
  labels: GradeLabels
  setting?: GradeSetting
  className?: string
}) {
  return (
    <SortableTh label={GRADE_LABEL} sortKey={GRADE_KEY} sort={sort} className={className} title={GRADE_TITLE}>
      <HelpTooltip ariaLabel="Grade rule and Vigor Threshold" glyph="⚙" placement="bottom">
        <span className={styles.body}>
          <strong>Grade</strong>
          <span>
            Each input reads rising, falling or neutral: the return ({labels.returnLabel}) and Conviction by their sign,
            Vigor against the Vigor Threshold (neutral within its margin).
          </span>
          <span>
            <b>A</b> when the return agrees with both Vigor and Conviction upward · <b>C</b> when with both downward, a
            candidate to exit · <b>B</b> otherwise, on watch · <b>—</b> without all three.
          </span>
          <span className={styles.row}>
            Vigor Threshold: <b>{fmtVigorThreshold(threshold, labels.averageOf)}</b>
            {threshold.base === 'average' && threshold.center !== null && (
              <span className={styles.muted}> (over {threshold.averagedOver} Vigors)</span>
            )}
          </span>
          {setting && <ThresholdControls setting={setting} averageOf={labels.averageOf} />}
          <span className={styles.counts}>{fmtGradeCounts(counts)}</span>
        </span>
      </HelpTooltip>
    </SortableTh>
  )
}

function ThresholdControls({ setting, averageOf }: { setting: GradeSetting; averageOf: string }) {
  const { threshold, onChange } = setting
  // The margin as typed; applied whenever it reads as a valid margin.
  const [margin, setMargin] = useState(String(threshold.margin))
  useEffect(() => setMargin(String(threshold.margin)), [threshold.margin])

  const changeMargin = (text: string) => {
    setMargin(text)
    const value = Number(text)
    if (text.trim() !== '' && Number.isFinite(value) && value >= 0 && value <= MAX_MARGIN && value !== threshold.margin) {
      onChange({ ...threshold, margin: value })
    }
  }

  return (
    <span className={styles.controls}>
      <label className={styles.control}>
        Centre
        <select
          value={threshold.base}
          onChange={(e) => onChange({ ...threshold, base: e.target.value as VigorThreshold['base'] })}
          aria-label="Vigor Threshold centre"
        >
          <option value="fixed50">Vigor {FIXED_VIGOR_CENTER}</option>
          <option value="average">{averageOf} average</option>
        </select>
      </label>
      <label className={styles.control}>
        ± margin
        <input
          type="number"
          min={0}
          max={MAX_MARGIN}
          step={1}
          value={margin}
          onChange={(e) => changeMargin(e.target.value)}
          onBlur={() => setMargin(String(threshold.margin))}
          aria-label="Vigor Threshold margin"
          className={styles.margin}
        />
      </label>
      {setting.saving && <span className={styles.muted}>Saving…</span>}
      {setting.error && <span className={styles.error}>{setting.error}</span>}
    </span>
  )
}
