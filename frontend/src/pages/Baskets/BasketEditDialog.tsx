import { useState, type FormEvent } from 'react'
import type { BasketStyle, BasketStyleKey } from '../../domain/basket/types'
import type { BasketChanges } from '../../domain/basket/IBasketRepository'
import { NO_STYLE_LABEL, styleTitle } from '../../domain/basket/style'
import { BasketDialog } from './BasketDialog'
import styles from './BasketDialog.module.css'

interface BasketEditDialogProps {
  initialName: string
  initialStyle: BasketStyleKey | null
  /** The Styles to pick from (the fixed five); "No Style" is always offered. */
  styles: BasketStyle[]
  /** Called with the name and the Style (null clears it). */
  onSubmit: (changes: Required<BasketChanges>) => Promise<void>
  onClose: () => void
}

/**
 * Edit a Personal Basket: its name and its Style. Picking a Style shows its
 * driver and sensitivities; "No Style" clears it.
 */
export function BasketEditDialog({ initialName, initialStyle, styles: options, onSubmit, onClose }: BasketEditDialogProps) {
  const [name, setName] = useState(initialName)
  const [style, setStyle] = useState<BasketStyleKey | null>(initialStyle)
  const [error, setError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const picked = options.find((s) => s.key === style)

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault()
    if (!name.trim()) return
    setSaving(true)
    setError(null)
    try {
      await onSubmit({ name: name.trim(), style })
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Something went wrong')
      setSaving(false)
    }
  }

  return (
    <BasketDialog title="Edit Basket" onClose={onClose}>
      <form onSubmit={handleSubmit}>
        <div className={styles.form}>
          <input
            aria-label="Basket name"
            placeholder="Basket name"
            maxLength={100}
            autoFocus
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
          <select
            aria-label="Style"
            value={style ?? ''}
            onChange={(e) => setStyle(e.target.value === '' ? null : (e.target.value as BasketStyleKey))}
          >
            <option value="">{NO_STYLE_LABEL}</option>
            {options.map((s) => (
              <option key={s.key} value={s.key} title={styleTitle(s)}>
                {s.name}
              </option>
            ))}
          </select>
        </div>
        <p className={styles.hint}>
          {picked ? (
            <>
              Driver: {picked.driver}
              <br />
              Sensitivities: {picked.sensitivities.join(', ')}
            </>
          ) : (
            'The economic behaviour this Basket bets on.'
          )}
        </p>
        {error && <p className={styles.error}>{error}</p>}
        <div className={styles.actions}>
          <button type="button" onClick={onClose}>
            Cancel
          </button>
          <button type="submit" disabled={saving || !name.trim()}>
            Save
          </button>
        </div>
      </form>
    </BasketDialog>
  )
}
