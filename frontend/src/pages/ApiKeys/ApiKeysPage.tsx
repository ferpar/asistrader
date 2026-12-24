import { FormEvent, useEffect, useState } from 'react'
import { observer } from '@legendapp/state/react'
import { useApiKeyStore } from '../../container/ContainerContext'
import styles from './ApiKeysPage.module.css'

const formatDate = (date: Date) => date.toLocaleString()

/** The key just created, shown this once with a copy button. */
function RevealedKey({ name, value, onDone }: { name: string; value: string; onDone: () => void }) {
  const [copied, setCopied] = useState(false)
  const copy = () => {
    void navigator.clipboard?.writeText(value).then(() => setCopied(true))
  }
  return (
    <div className={styles.revealed} role="status">
      <p>
        <strong>{name}</strong> is ready. Copy its key now: it won't be shown again.
      </p>
      <div className={styles.keyRow}>
        <code className={styles.key}>{value}</code>
        <button type="button" onClick={copy}>
          {copied ? 'Copied' : 'Copy'}
        </button>
        <button type="button" onClick={onDone}>
          Done
        </button>
      </div>
    </div>
  )
}

/**
 * API keys settings page (#151): keys an AI agent uses to play Simulations as
 * a Player, under the key's name. A `simulation` key reaches only the
 * Simulation's endpoints, never bars, quotes, Portfolios or Trades.
 */
export const ApiKeysPage = observer(function ApiKeysPage() {
  const store = useApiKeyStore()
  const [name, setName] = useState('')

  useEffect(() => {
    void store.load()
  }, [store])

  const keys = store.keys$.get()
  const revealed = store.revealed$.get()
  const loading = store.loading$.get()
  const creating = store.creating$.get()

  const handleCreate = async (event: FormEvent) => {
    event.preventDefault()
    if (await store.create(name)) setName('')
  }

  const handleRevoke = (id: number, keyName: string) => {
    if (window.confirm(`Revoke "${keyName}"? Agents using it will be refused from now on.`)) {
      void store.revoke(id)
    }
  }

  return (
    <div className={styles.page}>
      <h2>API keys</h2>
      <p className={styles.intro}>
        An API key lets an AI agent play Simulations through MCP, as a Player under the key's name. It reaches
        only the Simulation's endpoints: never your bars, quotes, Portfolios or Trades.
      </p>

      <form className={styles.createForm} onSubmit={handleCreate}>
        <label htmlFor="api-key-name">Name</label>
        <input
          id="api-key-name"
          value={name}
          maxLength={100}
          placeholder="e.g. Claude"
          onChange={(e) => setName(e.target.value)}
        />
        <button type="submit" className={styles.primary} disabled={creating || !name.trim()}>
          Create key
        </button>
      </form>
      {store.createError$.get() && <p className={styles.error}>{store.createError$.get()}</p>}

      {revealed && <RevealedKey name={revealed.name} value={revealed.key} onDone={() => store.dismissRevealed()} />}

      {store.error$.get() && <p className={styles.error}>{store.error$.get()}</p>}
      {store.revokeError$.get() && <p className={styles.error}>{store.revokeError$.get()}</p>}

      {loading ? (
        <p className={styles.empty}>Loading...</p>
      ) : keys.length === 0 ? (
        <p className={styles.empty}>No API keys yet.</p>
      ) : (
        <table className={styles.table}>
          <thead>
            <tr>
              <th>Name</th>
              <th>Scope</th>
              <th>Created</th>
              <th>Last used</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {keys.map((key) => (
              <tr key={key.id}>
                <td>{key.name}</td>
                <td>
                  <span className={styles.scope}>{key.scope}</span>
                </td>
                <td>{formatDate(key.createdAt)}</td>
                <td>{key.lastUsedAt ? formatDate(key.lastUsedAt) : 'Never'}</td>
                <td className={styles.actions}>
                  <button
                    type="button"
                    className={styles.danger}
                    aria-label={`Revoke ${key.name}`}
                    disabled={store.isRevoking(key.id)}
                    onClick={() => handleRevoke(key.id, key.name)}
                  >
                    Revoke
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  )
})
