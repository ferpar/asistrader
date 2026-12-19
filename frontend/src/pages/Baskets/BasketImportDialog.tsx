import { useRef, useState, type ChangeEvent, type FormEvent } from 'react'
import type { BasketImportEntry, BasketImportOutcome, BasketImportPreview } from '../../domain/basket/types'
import { BasketDialog } from './BasketDialog'
import styles from './BasketDialog.module.css'

/** The new Basket's name and description, for an import that creates one. */
export interface NewBasketDetails {
  name: string
  description: string | null
}

interface BasketImportDialogProps {
  /** The Personal Basket imported into; omitted when the import creates a new one. */
  into?: string
  /** Resolve the text's entries; writes nothing. */
  onPreview: (text: string) => Promise<BasketImportPreview>
  /** Import the text (into a new Basket with these details when `into` is omitted). */
  onImport: (text: string, details: NewBasketDetails) => Promise<BasketImportOutcome>
  /** Called once the import is written. */
  onImported: (outcome: BasketImportOutcome) => void
  onClose: () => void
}

const FORMAT_HINT =
  'Yahoo symbols (NVDA, SAN.MC) or TradingView Codes (NASDAQ:NVDA, BME:SAN), separated by commas, ' +
  'semicolons, spaces or new lines. A TradingView watchlist export works as is.'

function statusLabel(entry: BasketImportEntry): { text: string; className: string } {
  switch (entry.status) {
    case 'ok':
      return { text: entry.isNew ? 'Add (new instrument)' : 'Add', className: styles.ok }
    case 'duplicate':
      return { text: `Skip: ${entry.reason ?? 'duplicate'}`, className: styles.skip }
    case 'ambiguous':
      return { text: `Ambiguous: ${entry.candidates.join(', ')}`, className: styles.blocked }
    case 'unknown':
      return { text: entry.reason ?? 'Unknown', className: styles.blocked }
  }
}

function summary(preview: BasketImportPreview): string {
  const parts = [`${preview.toAdd} to add`]
  if (preview.skipped) parts.push(`${preview.skipped} skipped`)
  if (preview.blocked) parts.push(`${preview.blocked} unresolved`)
  return parts.join(' · ')
}

/**
 * Import instruments into a Personal Basket from a file or pasted text, or
 * create a new Basket from them. The text is resolved first (each entry's
 * symbol, name and Market shown) and nothing is written until the import is
 * confirmed. All or nothing: while any entry is unknown or ambiguous the
 * import can't go ahead; members the Basket already has are skipped. Editing
 * the text drops the preview, so what's confirmed is always what was shown.
 */
export function BasketImportDialog({ into, onPreview, onImport, onImported, onClose }: BasketImportDialogProps) {
  const creating = into === undefined
  const file = useRef<HTMLInputElement>(null)
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [text, setText] = useState('')
  const [preview, setPreview] = useState<BasketImportPreview | null>(null)
  const [busy, setBusy] = useState<'preview' | 'import' | null>(null)
  const [error, setError] = useState<string | null>(null)

  const changeText = (value: string) => {
    setText(value)
    setPreview(null)
  }

  const handleFile = async (e: ChangeEvent<HTMLInputElement>) => {
    const chosen = e.target.files?.[0]
    e.target.value = ''
    if (chosen) changeText(await chosen.text())
  }

  const handlePreview = async (e: FormEvent) => {
    e.preventDefault()
    if (!text.trim()) return
    setBusy('preview')
    setError(null)
    try {
      setPreview(await onPreview(text))
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to preview the import')
    } finally {
      setBusy(null)
    }
  }

  const handleImport = async () => {
    setBusy('import')
    setError(null)
    try {
      const outcome = await onImport(text, { name: name.trim(), description: description.trim() || null })
      if (outcome.basket) {
        onImported(outcome)
        return
      }
      // Something changed since the preview: show what blocks it now.
      setPreview({ entries: outcome.entries, toAdd: 0, skipped: outcome.skipped, blocked: outcome.blocked })
      setError('Nothing imported: some entries no longer resolve.')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to import')
    } finally {
      setBusy(null)
    }
  }

  const canImport =
    preview !== null && preview.blocked === 0 && preview.toAdd > 0 && (!creating || name.trim() !== '') && !busy

  return (
    <BasketDialog title={creating ? 'Import a new Basket' : `Import into ${into}`} onClose={onClose} wide>
      <form onSubmit={handlePreview}>
        {creating && (
          <>
            <label className={styles.field}>
              Name
              <input
                aria-label="Basket name"
                maxLength={100}
                autoFocus
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
            </label>
            <label className={styles.field}>
              Description (optional)
              <input aria-label="Description" value={description} onChange={(e) => setDescription(e.target.value)} />
            </label>
          </>
        )}
        <label className={styles.field}>
          Symbols or TradingView Codes
          <textarea
            aria-label="Symbols or TradingView Codes"
            placeholder="NVDA, SAN.MC, NASDAQ:MSFT, BME:BBVA"
            autoFocus={!creating}
            value={text}
            onChange={(e) => changeText(e.target.value)}
          />
        </label>
        <input
          ref={file}
          type="file"
          aria-label="Import file"
          accept=".txt,.csv,text/plain,text/csv"
          hidden
          onChange={handleFile}
        />
        <p className={styles.hint}>{FORMAT_HINT}</p>
        <div className={styles.actions}>
          <button type="button" onClick={() => file.current?.click()}>
            Load file…
          </button>
          <button type="submit" disabled={busy !== null || !text.trim()}>
            {busy === 'preview' ? 'Checking…' : 'Preview'}
          </button>
        </div>
      </form>
      {busy && <p className={styles.hint}>New symbols are looked up on the market; this can take a moment.</p>}
      {error && <p className={styles.error}>{error}</p>}
      {preview && (
        <>
          <p className={styles.summary} role="status">
            {summary(preview)}
          </p>
          {preview.blocked > 0 && (
            <p className={styles.hint}>
              Nothing is imported while an entry is unresolved: fix or remove it (an ambiguous TradingView Code can be
              replaced by the Yahoo symbol of the listing you mean) and preview again.
            </p>
          )}
          <table className={styles.preview}>
            <thead>
              <tr>
                <th>Entry</th>
                <th>Symbol</th>
                <th>Name</th>
                <th>Market</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {preview.entries.map((entry, i) => {
                const status = statusLabel(entry)
                return (
                  <tr key={i}>
                    <td>{entry.input}</td>
                    <td>{entry.symbol ?? '—'}</td>
                    <td>{entry.name ?? '—'}</td>
                    <td>{entry.market ?? '—'}</td>
                    <td className={status.className}>{status.text}</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
          <div className={styles.actions}>
            <button type="button" onClick={onClose}>
              Cancel
            </button>
            <button type="button" disabled={!canImport} onClick={handleImport}>
              {busy === 'import' ? 'Importing…' : creating ? `Create with ${preview.toAdd}` : `Import ${preview.toAdd}`}
            </button>
          </div>
        </>
      )}
    </BasketDialog>
  )
}
