import { useEffect, useId, useState, type FormEvent, type ReactNode } from 'react'
import { observer } from '@legendapp/state/react'
import { usePortfolioStore, useTickerStore } from '../../container/ContainerContext'
import { lookUpStartingPrice, type StartingPrice } from '../../domain/ticker/startingPrice'
import { StartingPriceLabel } from '../../components/StartingPrice'
import { localTodayIso, parseDateOnly } from '../../utils/dateOnly'
import { formatPrice } from '../../utils/priceFormat'
import { fmtMoney } from '../../components/portfolio/format'
import type { Decimal } from '../../domain/shared/Decimal'
import { priceOutside, sessionIsEarlier, unitsForAmount } from '../../domain/portfolio/priceCheck'
import {
  movesMoney,
  TRANSACTION_KIND_LABELS,
  type Portfolio,
  type PortfolioTransaction,
  type TransactionInput,
  type TransactionKind,
  type TransactionSession,
} from '../../domain/portfolio/types'
import { describeOutside } from './priceCheckText'
import { fmtDate } from './format'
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

/** What the market did for the ticker and date being entered: its session
 *  and stored FX rate, and, when the date is today, the price today starts
 *  from (its Quote, else its Last Close). */
interface MarketContext {
  key: string
  session: TransactionSession | null
  starting: StartingPrice | null
}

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
 *
 * For a ticker AsisTrader has (#134), the form suggests a price (today's
 * Quote, else its Last Close (#142); or the close of a past date's session)
 * and warns, without blocking,
 * when the Price is outside the session's range. A Buy can be sized from an
 * amount to invest in Portfolio currency. Price and Units only change when a
 * suggestion is clicked: they are what the broker reported.
 */
export const TransactionForm = observer(function TransactionForm({
  portfolio,
  heldTickers,
  initial,
  onSubmit,
  onCancel,
}: TransactionFormProps) {
  const tickerStore = useTickerStore()
  const portfolioStore = usePortfolioStore()
  const tickers = tickerStore.tickers$.get()
  const listId = useId()
  const [kind, setKind] = useState<TransactionKind>(initial?.kind ?? 'buy')
  const [date, setDate] = useState(initial ? initial.date.toLocaleDateString('en-CA') : localTodayIso())
  const [fields, setFields] = useState(() => fieldsOf(initial))
  const [error, setError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const [toInvest, setToInvest] = useState('')
  const [market, setMarket] = useState<MarketContext | null>(null)

  const money = movesMoney(kind)
  const set = (key: keyof typeof EMPTY) => (e: React.ChangeEvent<HTMLInputElement>) =>
    setFields((f) => ({ ...f, [key]: e.target.value }))

  const symbol = fields.ticker.trim().toUpperCase()
  const ticker = money ? undefined : tickers.find((t) => t.symbol === symbol)
  const isToday = date === localTodayIso()
  const marketKey = ticker && date ? `${ticker.symbol}|${date}` : null

  useEffect(() => {
    if (marketKey === null) return
    const [sym, on] = marketKey.split('|')
    let cancelled = false
    const session = portfolioStore.fetchSession(portfolio.id, sym, on).catch(() => null)
    const show = (starting: StartingPrice | null) =>
      session.then((s) => {
        if (!cancelled) setMarket({ key: marketKey, session: s, starting })
      })
    // Today starts from its Quote, else its Last Close, looked up once more
    // for the Quote it queued; a past date from its session alone.
    let stop = () => {}
    if (on === localTodayIso()) {
      stop = lookUpStartingPrice((s) => tickerStore.fetchStartingPrice(s), sym, show)
    } else {
      show(null)
    }
    return () => {
      cancelled = true
      stop()
    }
  }, [marketKey, portfolio.id, portfolioStore, tickerStore])

  const current = market !== null && market.key === marketKey ? market : null
  const session = current?.session?.session ?? null
  const fmt = (value: number) => formatPrice(value, ticker?.currency, ticker?.priceHint)
  const roundToHint = (value: number) => Number(value.toFixed(ticker?.priceHint ?? 4))

  const suggestedPrice: { value: number; label: ReactNode } | null = isToday
    ? current?.starting != null
      ? { value: current.starting.price, label: <StartingPriceLabel price={current.starting} fmt={fmt} /> }
      : null
    : session?.close != null
      ? { value: session.close, label: `Close ${fmtDate(session.date)}: ${fmt(session.close)}` }
      : null

  const price = Number(fields.price)
  const outside = ticker && date ? priceOutside(price, session, parseDateOnly(date)) : null

  const fees = fields.fees === '' ? 0 : Number(fields.fees)
  const fxRate = fields.fxRate !== '' ? Number(fields.fxRate) : (current?.session?.fxRate ?? null)
  const sizing =
    kind === 'buy' && toInvest !== ''
      ? fields.price === ''
        ? { hint: 'Enter a price to size the Buy.' }
        : fxRate === null
          ? { hint: 'No stored FX rate for this date: enter the FX rate to size the Buy.' }
          : (() => {
              const units = unitsForAmount(Number(toInvest), price, fees, fxRate)
              if (units === null) return { hint: 'The amount does not cover one unit.' }
              const invested = (units * price + fees) * fxRate
              return { units, invested }
            })()
      : null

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
      if (!initial) {
        setFields(EMPTY)
        setToInvest('')
      }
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
          {kind === 'buy' && (
            <label title="Not stored: suggests the whole units this amount buys, after fees">
              Amount to invest ({portfolio.currency})
              <input
                type="number"
                step="any"
                min="0"
                value={toInvest}
                onChange={(e) => setToInvest(e.target.value)}
                placeholder="optional"
              />
            </label>
          )}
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
      {!money && (suggestedPrice || sizing || outside) && (
        <div className={styles.formHints}>
          {suggestedPrice && (
            <button
              type="button"
              className={styles.suggestion}
              title="Use as the Price"
              onClick={() => setFields((f) => ({ ...f, price: String(roundToHint(suggestedPrice.value)) }))}
            >
              {suggestedPrice.label}
            </button>
          )}
          {sizing &&
            ('units' in sizing ? (
              <button
                type="button"
                className={styles.suggestion}
                title="Use as the Units"
                onClick={() => setFields((f) => ({ ...f, units: String(sizing.units) }))}
              >
                Suggested: {sizing.units} units (≈ {fmtMoney(sizing.invested, portfolio.currency)} invested)
              </button>
            ) : (
              <span className={styles.hint}>{sizing.hint}</span>
            ))}
          {outside && (
            <p className={styles.priceWarning} role="status">
              ⚠ Price {fields.price} is {describeOutside(outside, symbol, fmt)}.
              {sessionIsEarlier(outside.session, parseDateOnly(date)) && ` ${date} had no session.`}
            </p>
          )}
        </div>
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
