import { useId, useState, type FormEvent } from 'react'
import { observer } from '@legendapp/state/react'
import { useTickerStore } from '../../container/ContainerContext'
import { localTodayIso } from '../../utils/dateOnly'
import type { Decimal } from '../../domain/shared/Decimal'
import {
  movesMoney,
  TRANSACTION_KIND_LABELS,
  type Portfolio,
  type PortfolioTransaction,
  type TransactionInput,
  type TransactionKind,
} from '../../domain/portfolio/types'
import styles from './Portfolio.module.css'

interface TransactionFormProps {
  portfolio: Portfolio
  /** Tickers currently held, suggested when recording a Sell. */
  heldTickers: string[]
  /** The Transaction being edited; omitted when recording a new one. */
  initial?: PortfolioTransaction
  onSubmit: (input: TransactionInput) => Promise<void>
  onCancel?: () => void
}

const EMPTY = { ticker: '', units: '', price: '', fees: '', fxRate: '', amount: '', note: '' }

const str = (value: Decimal | null) => (value === null ? '' : String(value.toNumber()))

function fieldsOf(tx: PortfolioTransaction | undefined): typeof EMPTY {
  if (!tx) return EMPTY
  return {
    ticker: tx.ticker ?? '',
    units: str(tx.units),
    price: str(tx.price),
    fees: str(tx.fees),
    fxRate: str(tx.fxRate),
    amount: str(tx.amount),
    note: tx.note ?? '',
  }
}

const KINDS: TransactionKind[] = ['buy', 'sell', 'deposit', 'withdrawal']

/**
 * Validate the fields for the chosen kind and build the input, or return the
 * message to show the user.
 */
function toInput(
  kind: TransactionKind,
  date: string,
  fields: typeof EMPTY,
): TransactionInput | string {
  if (movesMoney(kind)) {
    const amount = Number(fields.amount)
    if (fields.amount === '' || !(amount > 0)) return 'A positive amount is required.'
    const note = fields.note.trim()
    return { kind, date, amount, ...(note ? { note } : {}) }
  }
  const ticker = fields.ticker.trim().toUpperCase()
  const units = Number(fields.units)
  const price = Number(fields.price)
  const fees = fields.fees === '' ? 0 : Number(fields.fees)
  const fxRate = fields.fxRate === '' ? undefined : Number(fields.fxRate)
  if (!ticker || !(units > 0) || !(price > 0) || !(fees >= 0)) {
    return 'Ticker, positive units and price are required; fees cannot be negative.'
  }
  if (fxRate !== undefined && !(fxRate > 0)) return 'The FX rate must be positive.'
  return { kind, date, ticker, units, price, fees, fxRate }
}

/**
 * Record or edit a Transaction. A Buy or Sell takes units and price as the
 * broker reported them on that date (stock splits are applied
 * automatically). A Buy may name any symbol (an unknown one is created and
 * its history loaded by the backend); a Sell consumes the oldest Lots first
 * and is rejected if it exceeds the units held. Leave the FX rate empty to
 * use the stored rate for the date. A Deposit or Withdrawal takes an amount
 * in the Portfolio's currency and an optional note; a Withdrawal beyond the
 * Cash available on its date is rejected.
 */
export const TransactionForm = observer(function TransactionForm({
  portfolio,
  heldTickers,
  initial,
  onSubmit,
  onCancel,
}: TransactionFormProps) {
  const tickerStore = useTickerStore()
  const tickers = tickerStore.tickers$.get()
  const listId = useId()
  const [kind, setKind] = useState<TransactionKind>(initial?.kind ?? 'buy')
  const [date, setDate] = useState(initial ? initial.date.toLocaleDateString('en-CA') : localTodayIso())
  const [fields, setFields] = useState(() => fieldsOf(initial))
  const [error, setError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)

  const money = movesMoney(kind)
  const set = (key: keyof typeof EMPTY) => (e: React.ChangeEvent<HTMLInputElement>) =>
    setFields((f) => ({ ...f, [key]: e.target.value }))

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault()
    const input = toInput(kind, date, fields)
    if (typeof input === 'string') {
      setError(input)
      return
    }
    setSaving(true)
    setError(null)
    try {
      await onSubmit(input)
      if (!initial) setFields(EMPTY)
      // The backend created an unknown ticker: let the rest of the app see it.
      if ('ticker' in input && !tickers.some((t) => t.symbol === input.ticker)) {
        tickerStore.loadTickers()
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : `Failed to save ${kind}`)
    } finally {
      setSaving(false)
    }
  }

  const suggestions =
    kind === 'buy'
      ? tickers
      : heldTickers.map((symbol) => ({ symbol, name: tickers.find((t) => t.symbol === symbol)?.name }))

  return (
    <form className={styles.buyForm} onSubmit={handleSubmit}>
      <label>
        Kind
        <select value={kind} onChange={(e) => setKind(e.target.value as TransactionKind)}>
          {KINDS.map((k) => (
            <option key={k} value={k}>
              {TRANSACTION_KIND_LABELS[k]}
            </option>
          ))}
        </select>
      </label>
      <label>
        Date
        <input type="date" value={date} max={localTodayIso()} onChange={(e) => setDate(e.target.value)} />
      </label>
      {money ? (
        <>
          <label>
            Amount ({portfolio.currency})
            <input type="number" step="any" min="0" value={fields.amount} onChange={set('amount')} />
          </label>
          <label>
            Note
            <input value={fields.note} onChange={set('note')} maxLength={200} placeholder="optional" />
          </label>
        </>
      ) : (
        <>
          <label>
            Ticker
            <input list={listId} value={fields.ticker} onChange={set('ticker')} placeholder="SAN.MC" />
            <datalist id={listId}>
              {suggestions.map((t) => (
                <option key={t.symbol} value={t.symbol}>{t.name ?? ''}</option>
              ))}
            </datalist>
          </label>
          <label>
            Units
            <input type="number" step="any" min="0" value={fields.units} onChange={set('units')} />
          </label>
          <label>
            Price
            <input type="number" step="any" min="0" value={fields.price} onChange={set('price')} />
          </label>
          <label>
            Fees
            <input type="number" step="any" min="0" value={fields.fees} onChange={set('fees')} placeholder="0" />
          </label>
          <label title={`Units of ${portfolio.currency} per unit of the instrument's currency`}>
            FX rate → {portfolio.currency}
            <input
              type="number"
              step="any"
              min="0"
              value={fields.fxRate}
              onChange={set('fxRate')}
              placeholder="stored"
            />
          </label>
        </>
      )}
      <button type="submit" className={styles.primary} disabled={saving}>
        {saving ? 'Saving…' : initial ? 'Save' : `Add ${TRANSACTION_KIND_LABELS[kind]}`}
      </button>
      {onCancel && (
        <button type="button" onClick={onCancel} disabled={saving}>
          Cancel
        </button>
      )}
      {error && <p className={styles.error}>{error}</p>}
    </form>
  )
})
