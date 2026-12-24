import { useEffect, useState, type FormEvent } from 'react'
import { observer } from '@legendapp/state/react'
import { useRouterStore, useSelectionRuleStore } from '../../container/ContainerContext'
import {
  MAX_REBALANCE_SESSIONS,
  MAX_TOP_N,
  MIN_REBALANCE_SESSIONS,
  type BacktestHorizon,
  type BacktestInput,
  type SelectionRule,
} from '../../domain/selectionRule/types'
import type { PresetChoice } from '../../domain/selectionRule/SelectionRuleStore'
import { Decimal } from '../../domain/shared/Decimal'
import { horizonLabel } from './format'
import styles from './Simulations.module.css'
import own from './SelectionRules.module.css'

const HORIZONS: BacktestHorizon[] = [3, 6, 12]

interface RuleFormProps {
  presets: PresetChoice[]
  rule: SelectionRule | null
  saving: boolean
  onSave: (input: { name: string; presetId: number; topN: number; rebalanceSessions: number }) => void
  onCancel: () => void
}

/** Create or edit a Selection Rule: a name, a Radar Preset, N and the cadence. */
function RuleForm({ presets, rule, saving, onSave, onCancel }: RuleFormProps) {
  const [name, setName] = useState(rule?.name ?? '')
  const [presetId, setPresetId] = useState<number | ''>(rule?.presetId ?? presets[0]?.id ?? '')
  const [topN, setTopN] = useState(rule?.topN ?? 5)
  const [cadence, setCadence] = useState(rule?.rebalanceSessions ?? 20)

  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (presetId === '') return
    onSave({ name: name.trim(), presetId, topN, rebalanceSessions: cadence })
  }

  return (
    <form className={own.form} onSubmit={submit} aria-label={rule ? `Edit ${rule.name}` : 'New Selection Rule'}>
      <label className={own.field}>
        Name
        <input value={name} onChange={(e) => setName(e.target.value)} maxLength={100} required />
      </label>
      <label className={own.field}>
        Radar Preset
        <select value={presetId} onChange={(e) => setPresetId(Number(e.target.value))} required>
          {presets.length === 0 && <option value="">No Presets: save one on the Radar</option>}
          {presets.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </select>
      </label>
      <label className={own.field}>
        Hold top N
        <input
          className={own.narrow}
          type="number"
          min={1}
          max={MAX_TOP_N}
          value={topN}
          onChange={(e) => setTopN(Number(e.target.value))}
          required
        />
      </label>
      <label className={own.field}>
        Rebalance every (sessions)
        <input
          className={own.narrow}
          type="number"
          min={MIN_REBALANCE_SESSIONS}
          max={MAX_REBALANCE_SESSIONS}
          value={cadence}
          onChange={(e) => setCadence(Number(e.target.value))}
          required
        />
      </label>
      <div className={own.actions}>
        <button type="submit" disabled={saving || presetId === ''}>
          {rule ? 'Save' : 'Create'}
        </button>
        <button type="button" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  )
}

interface BacktestFormProps {
  rule: SelectionRule
  starting: boolean
  onStart: (input: BacktestInput) => void
  onCancel: () => void
}

/** Start a Backtest of a rule: a start date, a Horizon, a currency, capital and fee. */
function BacktestForm({ rule, starting, onStart, onCancel }: BacktestFormProps) {
  const [startDate, setStartDate] = useState('')
  const [horizon, setHorizon] = useState<BacktestHorizon>(6)
  const [currency, setCurrency] = useState('')
  // Kept as typed and read through Decimal, so the money sent is exact.
  const [capital, setCapital] = useState('10000')
  const [feePct, setFeePct] = useState('0.1')
  const [invalid, setInvalid] = useState<string | null>(null)

  const submit = (e: FormEvent) => {
    e.preventDefault()
    let money: { capital: Decimal; fee: Decimal }
    try {
      money = { capital: Decimal.from(capital), fee: Decimal.from(feePct).div(Decimal.from(100)) }
    } catch {
      setInvalid('Enter the capital and the fee as numbers')
      return
    }
    setInvalid(null)
    onStart({
      startDate,
      horizonMonths: horizon,
      currency: currency.trim() ? currency.trim().toUpperCase() : null,
      ...money,
    })
  }

  return (
    <form className={own.form} onSubmit={submit} aria-label={`Backtest ${rule.name}`}>
      <label className={own.field}>
        Start date
        <input type="date" value={startDate} onChange={(e) => setStartDate(e.target.value)} min="2016-01-01" required />
      </label>
      <label className={own.field}>
        Horizon
        <select value={horizon} onChange={(e) => setHorizon(Number(e.target.value) as BacktestHorizon)}>
          {HORIZONS.map((h) => (
            <option key={h} value={h}>
              {horizonLabel(h)}
            </option>
          ))}
        </select>
      </label>
      <label className={own.field}>
        Currency
        <input
          className={own.narrow}
          value={currency}
          onChange={(e) => setCurrency(e.target.value)}
          placeholder="Default"
          pattern="[A-Za-z]{3}"
        />
      </label>
      <label className={own.field}>
        Capital
        <input type="number" min={1} step="any" value={capital} onChange={(e) => setCapital(e.target.value)} required />
      </label>
      <label className={own.field}>
        Fee (%)
        <input
          className={own.narrow}
          type="number"
          min={0}
          max={9.99}
          step={0.01}
          value={feePct}
          onChange={(e) => setFeePct(e.target.value)}
          required
        />
      </label>
      {invalid && <p className={styles.error}>{invalid}</p>}
      <div className={own.actions}>
        <button type="submit" disabled={starting}>
          Start Backtest
        </button>
        <button type="button" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  )
}

type Editing = { kind: 'new' } | { kind: 'edit'; rule: SelectionRule } | { kind: 'backtest'; rule: SelectionRule } | null

/**
 * Selection Rules (a Radar Preset, how many of its top instruments to hold,
 * how often to rebalance) and their Backtests, which run on the server and
 * then show in the list above and in the Training Record under the rule.
 */
export const SelectionRulesPanel = observer(function SelectionRulesPanel() {
  const store = useSelectionRuleStore()
  const router = useRouterStore()
  const [editing, setEditing] = useState<Editing>(null)

  useEffect(() => {
    store.load()
  }, [store])

  const rules = store.rules$.get()
  const presets = store.presets$.get()
  const saving = store.saving$.get()

  const save = async (input: Parameters<RuleFormProps['onSave']>[0]) => {
    const id = editing?.kind === 'edit' ? editing.rule.id : null
    if (await store.save(input, id)) setEditing(null)
  }

  const start = async (rule: SelectionRule, input: Parameters<BacktestFormProps['onStart']>[0]) => {
    const id = await store.startBacktest(rule.id, input)
    if (id !== null) router.navigate(`/portfolio/simulations/${id}`)
  }

  return (
    <section className={styles.section} aria-labelledby="selection-rules">
      <header className={styles.header}>
        <h3 id="selection-rules">Selection Rules</h3>
        {editing === null && (
          <button type="button" onClick={() => setEditing({ kind: 'new' })}>
            New rule
          </button>
        )}
      </header>
      <p className={styles.intro}>
        A Radar Preset, how many of its top instruments to hold (equally weighted) and how often to rebalance. A Backtest
        applies one over a past period, with no human choices, so you can compare your own Simulations against your
        rules. Presets with trade settings (trade filters, the flat view, a trade sort) can't be used.
      </p>
      {store.error$.get() && <p className={styles.error}>{store.error$.get()}</p>}
      {store.saveError$.get() && <p className={styles.error}>{store.saveError$.get()}</p>}
      {store.backtestError$.get() && <p className={styles.error}>{store.backtestError$.get()}</p>}

      {(editing?.kind === 'new' || editing?.kind === 'edit') && (
        <RuleForm
          key={editing.kind === 'edit' ? editing.rule.id : 'new'}
          presets={presets}
          rule={editing.kind === 'edit' ? editing.rule : null}
          saving={saving}
          onSave={save}
          onCancel={() => setEditing(null)}
        />
      )}
      {editing?.kind === 'backtest' && (
        <BacktestForm
          rule={editing.rule}
          starting={store.starting$.get()}
          onStart={(input) => start(editing.rule, input)}
          onCancel={() => setEditing(null)}
        />
      )}

      {store.loading$.get() && rules.length === 0 ? (
        <p className={styles.empty}>Loading…</p>
      ) : rules.length === 0 ? (
        <p className={styles.empty}>No Selection Rules yet.</p>
      ) : (
        <div className={styles.tableWrap}>
          <table className={styles.table}>
            <thead>
              <tr>
                <th>Rule</th>
                <th>Radar Preset</th>
                <th className={styles.num}>Holds</th>
                <th className={styles.num}>Rebalances every</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {rules.map((rule) => (
                <tr key={rule.id}>
                  <td>
                    {rule.name}
                    {rule.problem && <div className={own.problem}>{rule.problem}</div>}
                  </td>
                  <td>{rule.presetName ?? <span className={styles.muted}>Deleted</span>}</td>
                  <td className={styles.num}>top {rule.topN}</td>
                  <td className={styles.num}>{rule.rebalanceSessions} sessions</td>
                  <td>
                    <div className={own.actions}>
                      <button
                        type="button"
                        disabled={rule.problem !== null}
                        onClick={() => setEditing({ kind: 'backtest', rule })}
                      >
                        Backtest
                      </button>
                      <button type="button" onClick={() => setEditing({ kind: 'edit', rule })}>
                        Edit
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          if (window.confirm(`Delete ${rule.name}? Its Backtests stay, under its name.`)) store.remove(rule.id)
                        }}
                      >
                        Delete
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
})
