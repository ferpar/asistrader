import { useEffect, useState } from 'react'
import { observer } from '@legendapp/state/react'
import { useFundStore } from '../../container/ContainerContext'
import styles from './Portfolio.module.css'

/** Percent as typed, without float noise ("30", "12.5"). */
const toPercentText = (fraction: number) => String(Number((fraction * 100).toPrecision(12)))

/**
 * The user's Yearly Target: the return expected within a year, typed in
 * percent and saved on Enter or leaving the field. A per-user setting, like
 * the Home Market; the Holdings' Target Pace follows it without a reload.
 */
export const YearlyTargetInput = observer(function YearlyTargetInput() {
  const fundStore = useFundStore()
  const yearlyTarget = fundStore.yearlyTarget$.get()
  const [text, setText] = useState(() => toPercentText(yearlyTarget))
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => setText(toPercentText(yearlyTarget)), [yearlyTarget])

  const save = async () => {
    const pct = Number(text)
    // The backend accepts (0, 1000%]; anything else reverts to the saved value.
    if (text.trim() === '' || !Number.isFinite(pct) || pct <= 0 || pct > 1000) {
      setText(toPercentText(yearlyTarget))
      return
    }
    if (pct / 100 === yearlyTarget) return
    setSaving(true)
    setError(null)
    try {
      await fundStore.updateYearlyTarget(pct / 100)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to update Yearly Target')
      setText(toPercentText(yearlyTarget))
    } finally {
      setSaving(false)
    }
  }

  return (
    <label
      className={styles.homeMarket}
      title="The return you expect from a Holding within a year; Target Pace measures each Holding against it"
    >
      Yearly Target
      <input
        type="number"
        className={styles.yearlyTarget}
        value={text}
        min="0.1"
        max="1000"
        step="1"
        disabled={saving}
        onChange={(e) => setText(e.target.value)}
        onBlur={save}
        onKeyDown={(e) => {
          if (e.key === 'Enter') e.currentTarget.blur()
          if (e.key === 'Escape') setText(toPercentText(yearlyTarget))
        }}
        aria-label="Yearly Target in percent"
      />
      %
      {error && <span className={styles.error}>{error}</span>}
    </label>
  )
})
