import { useEffect, useState, type FormEvent } from 'react'
import { observer } from '@legendapp/state/react'
import { useBenchmarkStore, useSimulationPlayStore } from '../../container/ContainerContext'
import { HORIZONS, type HorizonMonths, type SimulationSettings } from '../../domain/simulation/play'
import type { Simulation, SimulationMode } from '../../domain/simulation/types'
import { MODE_LABELS } from '../../domain/simulation/types'
import { horizonLabel } from './format'
import styles from './Simulations.module.css'
import play from './Play.module.css'

const numberOrNull = (text: string): number | null => {
  const value = Number(text)
  return text.trim() === '' || !Number.isFinite(value) ? null : value
}

/**
 * Start a Simulation: Blind or Named, its Horizon, and optionally its
 * Benchmark, currency, capital and fee (blank takes the server's defaults).
 * A Named one may choose its start date; a Blind one's is chosen for it and
 * hidden. Either may choose its Benchmark (only an agent is held to the
 * default); a Blind one shows it under an alias while it is played.
 */
export const StartSimulationForm = observer(function StartSimulationForm({
  onStarted,
  onCancel,
}: {
  onStarted: (simulation: Simulation) => void
  onCancel: () => void
}) {
  const store = useSimulationPlayStore()
  const benchmarkStore = useBenchmarkStore()
  const [mode, setMode] = useState<SimulationMode>('blind')
  const [horizon, setHorizon] = useState<HorizonMonths>(3)
  const [benchmark, setBenchmark] = useState('')
  const [currency, setCurrency] = useState('')
  const [capital, setCapital] = useState('')
  const [feePct, setFeePct] = useState('')
  const [startDate, setStartDate] = useState('')

  useEffect(() => {
    benchmarkStore.loadBenchmarks().catch(() => undefined)
  }, [benchmarkStore])

  const benchmarks = benchmarkStore.benchmarks$.get()
  const named = mode === 'named'

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    const fee = numberOrNull(feePct)
    const settings: SimulationSettings = {
      mode,
      horizonMonths: horizon,
      benchmark: benchmark || null,
      currency: currency.trim().toUpperCase() || null,
      capital: numberOrNull(capital),
      fee: fee === null ? null : fee / 100,
      startDate: named ? startDate || null : null,
    }
    const simulation = await store.start(settings)
    if (simulation) onStarted(simulation)
  }

  return (
    <form className={play.panel} onSubmit={submit} aria-label="Start a Simulation">
      <h4>Start a Simulation</h4>
      <div className={play.controls}>
        <div className={play.field} role="radiogroup" aria-label="Mode">
          Mode
          <div className={play.radio}>
            {(['blind', 'named'] as const).map((m) => (
              <label key={m}>
                <input type="radio" name="mode" checked={mode === m} onChange={() => setMode(m)} /> {MODE_LABELS[m]}
              </label>
            ))}
          </div>
        </div>
        <label className={play.field}>
          Horizon
          <select value={horizon} onChange={(e) => setHorizon(Number(e.target.value) as HorizonMonths)}>
            {HORIZONS.map((h) => (
              <option key={h} value={h}>
                {horizonLabel(h)}
              </option>
            ))}
          </select>
        </label>
        <label className={play.field}>
          Benchmark
          <select value={benchmark} onChange={(e) => setBenchmark(e.target.value)}>
            <option value="">Default (S&amp;P 500)</option>
            {benchmarks.map((b) => (
              <option key={b.symbol} value={b.symbol}>
                {b.name ? `${b.name} (${b.symbol})` : b.symbol}
              </option>
            ))}
          </select>
        </label>
        {named && (
          <label className={play.field}>
            Start date
            <input type="date" value={startDate} onChange={(e) => setStartDate(e.target.value)} />
          </label>
        )}
        <label className={play.field}>
          Currency
          <input
            className={play.number}
            value={currency}
            maxLength={3}
            placeholder="Default"
            onChange={(e) => setCurrency(e.target.value.toUpperCase())}
          />
        </label>
        <label className={play.field}>
          Capital
          <input
            className={play.number}
            type="number"
            min={1}
            step="any"
            value={capital}
            placeholder="10000"
            onChange={(e) => setCapital(e.target.value)}
          />
        </label>
        <label className={play.field}>
          Fee (% of each fill)
          <input
            className={play.number}
            type="number"
            min={0}
            max={9.99}
            step="any"
            value={feePct}
            placeholder="0.1"
            onChange={(e) => setFeePct(e.target.value)}
          />
        </label>
      </div>
      <p className={styles.muted}>
        {named
          ? 'Named: real instruments, prices and dates. Leave the start date blank for a random one.'
          : 'Blind: instruments go by aliases (the Benchmark too), prices are rebased to 100, and the start date is hidden.'}
      </p>
      {store.startError$.get() && <p className={styles.error}>{store.startError$.get()}</p>}
      <div className={play.controls}>
        <button type="submit" className={`${play.button} ${play.primary}`} disabled={store.starting$.get()}>
          {store.starting$.get() ? 'Starting…' : 'Start'}
        </button>
        <button type="button" className={play.button} onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  )
})
