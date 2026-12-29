import styles from './Segmented.module.css'

/** A labelled row of buttons, one of them on: a choice between a few options. */
export function Segmented<T extends string>({
  label,
  options,
  value,
  onChange,
}: {
  label: string
  options: readonly (readonly [T, string])[]
  value: T
  onChange: (value: T) => void
}) {
  return (
    <div className={styles.segmented} role="group" aria-label={label}>
      <span className={styles.segmentedLabel}>{label}</span>
      {options.map(([v, text]) => (
        <button
          key={v}
          type="button"
          className={v === value ? `${styles.segment} ${styles.segmentOn}` : styles.segment}
          aria-pressed={v === value}
          onClick={() => onChange(v)}
        >
          {text}
        </button>
      ))}
    </div>
  )
}
