import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { observer } from '@legendapp/state/react'
import { useRadarStore, useSimulationPlayStore } from '../../container/ContainerContext'
import { RadarFilterBar } from '../../components/radar/RadarFilterBar'
import { fmtMoney, fmtPct } from '../../components/portfolio/format'
import { signClass } from '../../components/portfolio/signClass'
import { DEFAULT_VIEW_STATE, mergeWithDefault, type RadarViewState } from '../../domain/radar/filterSort'
import { TRANSACTION_KIND_LABELS } from '../../domain/portfolio/types'
import type { Decimal } from '../../domain/shared/Decimal'
import { MIN_ADVANCE } from '../../domain/simulation/play'
import { simulatedRadarRows, type SimulatedCard } from '../../domain/simulation/simulatedRadar'
import { MODE_LABELS, sessionLabel, type Simulation, type SimulationOrder } from '../../domain/simulation/types'
import { formatPrice } from '../../utils/priceFormat'
import { fmtPrice, fmtUnits } from '../Portfolio/format'
import { OrderForm, type OrderDraft } from './OrderForm'
import { SimulatedRadarCard } from './SimulatedRadarCard'
import { fmtReturn, horizonLabel } from './format'
import styles from './Simulations.module.css'
import play from './Play.module.css'

const money = (value: Decimal, currency: string) => fmtMoney(value.toNumber(), currency)

const rebasedFmt = new Intl.NumberFormat('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })

/** How a price on the Radar reads: in the Simulation's currency when Named, a rebased number when Blind. */
function priceFormatter(simulation: Simulation): (value: number) => string {
  if (simulation.mode === 'blind') return (value) => rebasedFmt.format(value)
  return (value) => formatPrice(value, simulation.currency, null)
}

function orderSize(order: SimulationOrder, currency: string): string {
  if (order.amount) return money(order.amount, currency)
  if (order.fraction !== null) return `${fmtPct(order.fraction, 0)} of the holding`
  return `${fmtUnits(order.units)} units`
}

/** The Radar Presets the user saved on the live Radar, applied to this one (trade settings set aside). */
const PresetSelect = observer(function PresetSelect({ onApply }: { onApply: (view: RadarViewState) => void }) {
  const radar = useRadarStore()
  const presets = radar.presets$.get()
  const [selected, setSelected] = useState('')

  useEffect(() => {
    radar.loadPresets()
  }, [radar])

  return (
    <label className={play.field}>
      Radar Preset
      <select
        value={selected}
        onChange={(e) => {
          setSelected(e.target.value)
          const preset = presets.find((p) => String(p.id) === e.target.value)
          onApply(preset ? mergeWithDefault(preset.config) : DEFAULT_VIEW_STATE)
        }}
      >
        <option value="">None</option>
        {presets.map((p) => (
          <option key={p.id} value={p.id}>
            {p.name}
          </option>
        ))}
      </select>
    </label>
  )
})

interface SimulationPlayPageProps {
  simulationId: number
  /** Called once the Simulation reached its Horizon: its review (and Reveal) takes over. */
  onFinished: () => void
  back: ReactNode
}

/**
 * Playing a Simulation (#158): the Radar of the Simulation Date (the server's
 * cards, with the user's Radar Presets and the card filters and sorts), the
 * Simulated Portfolio's Cash, Holdings and pending orders, and the choices:
 * Buy by amount and Sell (units when Named, a share of the holding when
 * Blind), each with an optional Rationale; cancel a pending order; advance
 * the clock. Everything comes from the Simulation endpoints, so nothing
 * after the Simulation Date reaches the browser.
 */
export const SimulationPlayPage = observer(function SimulationPlayPage({
  simulationId,
  onFinished,
  back,
}: SimulationPlayPageProps) {
  const store = useSimulationPlayStore()
  const [view, setView] = useState<RadarViewState>(DEFAULT_VIEW_STATE)
  // The order being composed, drawn where it was asked for: under its card, or by the Holdings.
  const [draft, setDraft] = useState<(OrderDraft & { at: 'card' | 'holdings' }) | null>(null)
  const [sessions, setSessions] = useState(String(MIN_ADVANCE))

  useEffect(() => {
    store.open(simulationId)
    return () => store.close()
  }, [store, simulationId])

  const simulation = store.simulation$.get()
  const radar = store.radar$.get()
  const portfolio = store.portfolio$.get()
  const busy = store.busy$.get()
  const actionError = store.actionError$.get()
  const finished = simulation !== null && simulation.id === simulationId && simulation.status !== 'active'

  useEffect(() => {
    if (finished) onFinished()
  }, [finished, onFinished])

  const rows = useMemo(
    () => (radar?.status === 'ready' ? simulatedRadarRows(radar.instruments, view) : []),
    [radar, view],
  )

  if (store.error$.get()) {
    return (
      <section>
        {back}
        <p className={styles.error}>{store.error$.get()}</p>
      </section>
    )
  }
  if (!simulation || simulation.id !== simulationId) {
    return (
      <section>
        {back}
        <p className={styles.empty}>Loading…</p>
      </section>
    )
  }

  const currency = simulation.currency
  const blind = simulation.mode === 'blind'
  const fmt = priceFormatter(simulation)
  const holdings = portfolio?.holdings ?? []
  const held = new Map(holdings.map((h) => [h.instrument, h]))
  const radarReady = radar?.status === 'ready'
  const canOrder = radarReady && !busy && !finished

  const sellDraft = (instrument: string, at: 'card' | 'holdings') => ({
    side: 'sell' as const,
    instrument,
    held: held.get(instrument)?.units ?? null,
    at,
  })

  const orderForm = (at: 'card' | 'holdings', instrument?: string) =>
    draft &&
    draft.at === at &&
    (instrument === undefined || draft.instrument === instrument) && (
      <OrderForm
        key={`${draft.side}-${draft.instrument}`}
        draft={draft}
        mode={simulation.mode}
        currency={currency}
        availableCash={portfolio?.availableCash ?? null}
        busy={busy}
        onSubmit={async (order) => {
          if (await store.placeOrder(order)) setDraft(null)
        }}
        onCancel={() => setDraft(null)}
      />
    )

  const advanceBy = Number(sessions)
  const advance = async (step: number | 'horizon') => {
    setDraft(null)
    await store.advance(step)
  }

  return (
    <section>
      {back}
      <header className={styles.header}>
        <h2>Simulation #{simulation.id}</h2>
        <span className={styles.muted}>
          Playing · {MODE_LABELS[simulation.mode]} · {horizonLabel(simulation.horizonMonths)} ·{' '}
          {sessionLabel(simulation.sessionsElapsed)}
          {simulation.simulationDate && ` · ${simulation.simulationDate} (Horizon ${simulation.horizonDate})`} ·
          Benchmark {simulation.benchmark}
        </span>
      </header>
      <p className={styles.banner}>
        {blind
          ? 'Blind: instruments go by aliases, prices are rebased to 100 and days are sessions since the start. '
          : 'Named: what was known at the close of the Simulation Date, and nothing after it. '}
        Orders placed today fill at the next session's open once you advance the clock.
      </p>
      {actionError && <p className={styles.error}>{actionError}</p>}

      <section className={styles.section} aria-labelledby="play-portfolio">
        <h3 id="play-portfolio">Simulated Portfolio</h3>
        {portfolio && (
          <div className={styles.kpis}>
            <div className={styles.kpi}>
              <span className={styles.kpiLabel}>Cash</span>
              <span className={styles.kpiValue}>{money(portfolio.cash, currency)}</span>
            </div>
            <div className={styles.kpi}>
              <span className={styles.kpiLabel}>Available for Buys</span>
              <span className={styles.kpiValue}>{money(portfolio.availableCash, currency)}</span>
            </div>
            <div className={styles.kpi}>
              <span className={styles.kpiLabel}>Total Value</span>
              <span className={styles.kpiValue}>{money(portfolio.totalValue, currency)}</span>
            </div>
            <div className={styles.kpi}>
              <span className={styles.kpiLabel}>Return on capital</span>
              <span className={`${styles.kpiValue} ${signClass(portfolio.totalReturnPct)}`}>
                {fmtReturn(portfolio.totalReturnPct)}
              </span>
            </div>
          </div>
        )}

        <div className={play.controls} role="group" aria-label="Clock">
          <label className={play.field}>
            Sessions
            <input
              className={play.number}
              type="number"
              min={1}
              step={1}
              value={sessions}
              onChange={(e) => setSessions(e.target.value)}
              aria-label="Sessions to advance"
            />
          </label>
          <button
            type="button"
            className={`${play.button} ${play.primary}`}
            disabled={busy || !Number.isInteger(advanceBy) || advanceBy < 1}
            onClick={() => advance(advanceBy)}
          >
            Advance
          </button>
          <button type="button" className={play.button} disabled={busy} onClick={() => advance('horizon')}>
            Advance to the Horizon
          </button>
          <span className={styles.muted}>
            At least {MIN_ADVANCE} sessions at a time; when fewer are left, advance to the Horizon.
          </span>
        </div>

        {orderForm('holdings')}

        <h4>Holdings</h4>
        {holdings.length === 0 ? (
          <p className={styles.empty}>Nothing held.</p>
        ) : (
          <div className={styles.tableWrap}>
            <table className={styles.table}>
              <thead>
                <tr>
                  <th>Instrument</th>
                  <th className={styles.num}>Units</th>
                  <th className={styles.num}>{blind ? 'Price (rebased)' : 'Price'}</th>
                  <th className={styles.num}>Value</th>
                  <th className={styles.num}>Gain</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {holdings.map((h) => (
                  <tr key={h.instrument}>
                    <td>
                      {h.instrument}
                      {h.name && <span className={styles.disclosed}>{h.name}</span>}
                    </td>
                    <td className={styles.num}>{fmtUnits(h.units)}</td>
                    <td className={styles.num}>{fmtPrice(h.price)}</td>
                    <td className={styles.num}>{money(h.value, currency)}</td>
                    <td className={`${styles.num} ${signClass(h.unrealizedGain.toNumber())}`}>
                      {money(h.unrealizedGain, currency)}
                      {h.unrealizedGainPct !== null && ` (${fmtReturn(h.unrealizedGainPct)})`}
                    </td>
                    <td>
                      <button
                        type="button"
                        className={`${play.button} ${play.small}`}
                        disabled={!canOrder}
                        onClick={() => setDraft(sellDraft(h.instrument, 'holdings'))}
                        aria-label={`Sell ${h.instrument}`}
                      >
                        Sell
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        <h4>Pending orders</h4>
        {!portfolio || portfolio.pendingOrders.length === 0 ? (
          <p className={styles.empty}>None.</p>
        ) : (
          <div className={styles.tableWrap}>
            <table className={styles.table}>
              <thead>
                <tr>
                  <th>Side</th>
                  <th>Instrument</th>
                  <th className={styles.num}>Size</th>
                  <th>Rationale</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {portfolio.pendingOrders.map((o) => (
                  <tr key={o.id}>
                    <td>{TRANSACTION_KIND_LABELS[o.side]}</td>
                    <td>{o.instrument}</td>
                    <td className={styles.num}>{orderSize(o, currency)}</td>
                    <td className={styles.rationale}>{o.rationale ?? <span className={styles.muted}>—</span>}</td>
                    <td>
                      <button
                        type="button"
                        className={`${play.button} ${play.small}`}
                        disabled={busy}
                        onClick={() => store.cancelOrder(o.id)}
                        aria-label={`Cancel order ${o.id}`}
                      >
                        Cancel
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className={styles.section} aria-labelledby="play-radar">
        <div className={play.headingRow}>
          <h3 id="play-radar">Radar</h3>
          <span className={play.count}>
            {sessionLabel(simulation.sessionsElapsed)}
            {radar?.status === 'ready' && radar.date && ` · close of ${radar.date}`}
          </span>
        </div>
        {!radarReady ? (
          <p className={play.pending} role="status">
            Computing the Radar for this Simulation Date…
          </p>
        ) : (
          <>
            {radar.benchmark && (
              <div className={styles.section}>
                <h4>Benchmark</h4>
                <SimulatedRadarCard card={radar.benchmark} fmt={fmt} />
              </div>
            )}
            <div className={play.controls}>
              <PresetSelect onApply={setView} />
            </div>
            <RadarFilterBar value={view} onChange={setView} onReset={() => setView(DEFAULT_VIEW_STATE)} withoutTrades />
            <div className={play.headingRow}>
              <h4>Instruments</h4>
              <span className={play.count}>
                {rows.length} of {radar.instruments.length} cards
              </span>
            </div>
            {rows.length === 0 ? (
              <p className={styles.empty}>No instruments match the current filters.</p>
            ) : (
              <div className={play.cardList}>
                {rows.map((card: SimulatedCard) => {
                  const holding = held.get(card.id)
                  return (
                    <SimulatedRadarCard
                      key={card.id}
                      card={card}
                      fmt={fmt}
                      footer={
                        <div className={play.cardFooter}>
                          {holding && (
                            <span className={play.held}>
                              Held: {fmtUnits(holding.units)} units · {money(holding.value, currency)}
                            </span>
                          )}
                          {holding && (
                            <button
                              type="button"
                              className={`${play.button} ${play.small}`}
                              disabled={!canOrder}
                              onClick={() => setDraft(sellDraft(card.id, 'card'))}
                              aria-label={`Sell ${card.id}`}
                            >
                              Sell
                            </button>
                          )}
                          <button
                            type="button"
                            className={`${play.button} ${play.small} ${play.primary}`}
                            disabled={!canOrder || !!card.indicators.error}
                            onClick={() => setDraft({ side: 'buy', instrument: card.id, held: null, at: 'card' })}
                            aria-label={`Buy ${card.id}`}
                          >
                            Buy
                          </button>
                        </div>
                      }
                      order={orderForm('card', card.id)}
                    />
                  )
                })}
              </div>
            )}
          </>
        )}
      </section>
    </section>
  )
})
