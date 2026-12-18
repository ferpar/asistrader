import { observer } from '@legendapp/state/react'
import { useConvictionStore } from '../../container/ContainerContext'
import { convictionTone, describeConvictionHistory, fmtConviction } from '../../domain/conviction/format'
import { CONVICTION_VALUES, type ConvictionValue } from '../../domain/conviction/types'
import styles from './ConvictionCell.module.css'

const NONE = ''

/**
 * A table cell editing the user's Conviction about `symbol` with a compact
 * select (−2…+2 or none), coloured red to green. Hovering shows the dated
 * history, newest first. Reads and writes the shared ConvictionStore, so a
 * change shows in every table listing the instrument.
 */
export const ConvictionCell = observer(function ConvictionCell({
  symbol,
  className,
}: {
  symbol: string
  className?: string
}) {
  const store = useConvictionStore()
  const conviction = store.of(symbol)
  const value = conviction?.value ?? null
  const saving = store.isSaving(symbol)
  const error = store.errorOf(symbol)
  const history = describeConvictionHistory(conviction?.history ?? [])

  const change = (raw: string) => {
    const next = raw === NONE ? null : (Number(raw) as ConvictionValue)
    void store.set(symbol, next)
  }

  return (
    <td className={className}>
      <select
        className={`${styles.select} ${styles[convictionTone(value)]} ${error ? styles.failed : ''}`}
        value={value === null ? NONE : String(value)}
        disabled={saving}
        onChange={(e) => change(e.target.value)}
        title={error ? `Not saved: ${error}. ${history}` : history}
        aria-label={`Conviction of ${symbol}`}
      >
        <option value={NONE}>{fmtConviction(null)}</option>
        {CONVICTION_VALUES.map((v) => (
          <option key={v} value={String(v)} className={styles[convictionTone(v)]}>
            {fmtConviction(v)}
          </option>
        ))}
      </select>
    </td>
  )
})
