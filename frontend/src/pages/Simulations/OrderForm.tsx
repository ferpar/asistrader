import { useState, type FormEvent } from 'react'
import { fmtMoney } from '../../components/portfolio/format'
import type { Decimal } from '../../domain/shared/Decimal'
import type { OrderRequest } from '../../domain/simulation/play'
import type { SimulationMode } from '../../domain/simulation/types'
import { fmtUnits } from '../Portfolio/format'
import styles from './Simulations.module.css'
import play from './Play.module.css'

/** The order being composed: a Buy of a card, or a Sell of a holding. */
export interface OrderDraft {
  side: 'buy' | 'sell'
  instrument: string
  /** The units held, for a Sell. */
  held: Decimal | null
}

interface OrderFormProps {
  draft: OrderDraft
  mode: SimulationMode
  currency: string
  /** The Cash pending Buys leave. */
  availableCash: Decimal | null
  busy: boolean
  onSubmit: (order: OrderRequest) => void
  onCancel: () => void
}

/**
 * Place a Buy (an amount, fee included) or a Sell (units held when Named, a
 * share of the holding when Blind, whose units are on the rebased basis),
 * with an optional Rationale. It fills at the next session's open once the
 * clock moves past the Simulation Date.
 */
export function OrderForm({ draft, mode, currency, availableCash, busy, onSubmit, onCancel }: OrderFormProps) {
  const blind = mode === 'blind'
  const [amount, setAmount] = useState('')
  const [units, setUnits] = useState(draft.held ? draft.held.toString() : '')
  const [percent, setPercent] = useState('100')
  const [rationale, setRationale] = useState('')

  const size = (() => {
    if (draft.side === 'buy') return Number(amount)
    return blind ? Number(percent) / 100 : Number(units)
  })()
  const valid = Number.isFinite(size) && size > 0 && (draft.side === 'buy' || !blind || size <= 1)

  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (!valid) return
    const base = { instrument: draft.instrument, rationale: rationale.trim() || null }
    if (draft.side === 'buy') onSubmit({ side: 'buy', amount: size, ...base })
    else if (blind) onSubmit({ side: 'sell', fraction: size, ...base })
    else onSubmit({ side: 'sell', units: size, ...base })
  }

  const title = `${draft.side === 'buy' ? 'Buy' : 'Sell'} ${draft.instrument}`
  return (
    <form className={play.panel} onSubmit={submit} aria-label={title}>
      <h4>{title}</h4>
      <div className={play.controls}>
        {draft.side === 'buy' ? (
          <label className={play.field}>
            Amount ({currency}, fee included)
            <input
              className={play.number}
              type="number"
              min={0}
              step="any"
              value={amount}
              autoFocus
              onChange={(e) => setAmount(e.target.value)}
            />
          </label>
        ) : blind ? (
          <label className={play.field}>
            Share of the holding (%)
            <input
              className={play.number}
              type="number"
              min={1}
              max={100}
              step="any"
              value={percent}
              autoFocus
              onChange={(e) => setPercent(e.target.value)}
            />
          </label>
        ) : (
          <label className={play.field}>
            Units
            <input
              className={play.number}
              type="number"
              min={0}
              step="any"
              value={units}
              autoFocus
              onChange={(e) => setUnits(e.target.value)}
            />
          </label>
        )}
        <label className={play.field}>
          Rationale (optional)
          <textarea value={rationale} maxLength={2000} onChange={(e) => setRationale(e.target.value)} />
        </label>
      </div>
      <p className={styles.muted}>
        {draft.side === 'buy'
          ? availableCash && `Available for Buys: ${fmtMoney(availableCash.toNumber(), currency)}. `
          : draft.held && `Held: ${fmtUnits(draft.held)} units${blind ? ' (rebased)' : ''}. `}
        Fills at the next session's open once the clock moves on.
      </p>
      <div className={play.controls}>
        <button type="submit" className={`${play.button} ${play.primary}`} disabled={busy || !valid}>
          Place {draft.side === 'buy' ? 'Buy' : 'Sell'}
        </button>
        <button type="button" className={play.button} onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  )
}
