import { useMemo, useState } from 'react'
import { CollapsibleSection } from '../../components/CollapsibleSection'
import { fmtMoney, fmtXirr } from '../../components/portfolio/format'
import { PAYOUT_SIMULATION_YEARS, simulatePayouts } from '../../domain/portfolio/payoutSimulation'
import type { PortfolioSummary } from '../../domain/portfolio/types'
import { fmtDate } from './format'
import { PayoutSimulationChart } from './PayoutSimulationChart'
import styles from './Portfolio.module.css'

const DEFAULT_PAYOUT_RATIO_PCT = 50

/**
 * Above this (10,000%, where `fmtXirr` stops showing figures) an XIRR is the
 * blow-up of a young Portfolio, not a rate to compound for ten years: it is
 * not prefilled.
 */
const MAX_PREFILLED_RATE = 100

/** A rate as percent text, without float noise ("12.34"). */
const toPercentText = (fraction: number) => String(Number((fraction * 100).toFixed(2)))

/** The typed rate as a fraction, or null when it is not a usable rate (above −100%). */
function parseRate(text: string): number | null {
  if (text.trim() === '') return null
  const pct = Number(text)
  return Number.isFinite(pct) && pct > -100 ? pct / 100 : null
}

/**
 * The Payout Simulation: the Portfolio's Total Value compounded yearly for ten
 * years at its XIRR (or a rate the user types instead), paying out the Payout
 * Ratio of each year's Gain, beside the same compounding without Payouts.
 * A what-if: the rate and the ratio are not saved and nothing changes the
 * Portfolio.
 */
export function PayoutSimulationSection({ summary }: { summary: PortfolioSummary }) {
  const ccy = summary.currency
  const xirr = summary.xirr
  const prefill = xirr !== null && xirr <= MAX_PREFILLED_RATE ? xirr : null
  const startValue = summary.totalValue.toNumber()
  // null follows the XIRR (also when the summary reloads); text is the user's own rate.
  const [rateOverride, setRateOverride] = useState<string | null>(null)
  const rateText = rateOverride ?? (prefill === null ? '' : toPercentText(prefill))
  const [payoutRatioPct, setPayoutRatioPct] = useState(DEFAULT_PAYOUT_RATIO_PCT)

  const rate = parseRate(rateText)
  const simulation = useMemo(
    () =>
      rate === null
        ? null
        : simulatePayouts({ startValue, rate, payoutRatio: payoutRatioPct / 100, start: summary.asOf }),
    [startValue, rate, payoutRatioPct, summary.asOf],
  )
  const usesXirr = prefill !== null && rateOverride === null

  return (
    <CollapsibleSection title="Payout Simulation" persistKey="portfolio-payout-simulation" defaultExpanded={false}>
      <div className={styles.sectionSettings}>
        <label className={styles.homeMarket} title="The yearly rate the Total Value compounds at; the Portfolio's XIRR unless you type another">
          Yearly rate
          <input
            type="number"
            className={styles.yearlyTarget}
            value={rateText}
            step="0.5"
            onChange={(e) => setRateOverride(e.target.value)}
            aria-label="Yearly rate in percent"
          />
          %
        </label>
        {prefill !== null && !usesXirr && (
          <button type="button" className={styles.link} onClick={() => setRateOverride(null)}>
            Use XIRR ({fmtXirr(prefill)})
          </button>
        )}
        {usesXirr && <span className={styles.hint}>The Portfolio's XIRR</span>}
        <label className={styles.homeMarket} title="The share of each year's Gain taken out; the rest is reinvested">
          Payout Ratio
          <input
            type="range"
            min="0"
            max="100"
            step="5"
            value={payoutRatioPct}
            onChange={(e) => setPayoutRatioPct(Number(e.target.value))}
            aria-label="Payout Ratio in percent"
          />
          <span className={styles.payoutRatioValue}>{payoutRatioPct}%</span>
        </label>
      </div>

      {simulation === null ? (
        <p className={styles.hint}>
          {rateOverride !== null
            ? 'Type a yearly rate above −100% to simulate.'
            : xirr === null
              ? 'This Portfolio has no XIRR to start from. Type a yearly rate to simulate.'
              : `The Portfolio's XIRR (${fmtXirr(xirr)}) is too extreme to compound, as happens while a Portfolio is young. Type a yearly rate to simulate.`}
        </p>
      ) : (
        <>
          <div className={styles.kpis}>
            <div className={styles.kpi}>
              <span className={styles.kpiLabel}>Total Value today</span>
              <span className={styles.kpiValue}>{fmtMoney(startValue, ccy)}</span>
            </div>
            <div className={styles.kpi}>
              <span className={styles.kpiLabel}>Paid out in {PAYOUT_SIMULATION_YEARS} years</span>
              <span className={styles.kpiValue}>{fmtMoney(simulation.totalPayout, ccy)}</span>
            </div>
            <div className={styles.kpi}>
              <span className={styles.kpiLabel}>Final value with Payouts</span>
              <span className={styles.kpiValue}>{fmtMoney(simulation.finalValue, ccy)}</span>
            </div>
            <div className={styles.kpi}>
              <span className={styles.kpiLabel}>Final value without Payouts</span>
              <span className={styles.kpiValue}>{fmtMoney(simulation.finalValueWithoutPayouts, ccy)}</span>
            </div>
            <div className={`${styles.kpi} ${styles.kpiDerived}`} title="Final value without Payouts minus final value with them">
              <span className={styles.kpiLabel}>What the Payouts cost</span>
              <span className={styles.kpiValue}>{fmtMoney(simulation.payoutCost, ccy)}</span>
            </div>
          </div>

          <PayoutSimulationChart
            simulation={simulation}
            startValue={startValue}
            startDate={fmtDate(summary.asOf)}
            currency={ccy}
          />

          <div className={styles.tableWrap}>
            <table className={styles.table}>
              <thead>
                <tr>
                  <th>Year</th>
                  <th>Ends</th>
                  <th className={styles.num}>Start value</th>
                  <th className={styles.num}>Gain</th>
                  <th className={styles.num}>Payout</th>
                  <th className={styles.num}>End value</th>
                  <th className={styles.num}>Payouts to date</th>
                  <th className={styles.num}>End value without Payouts</th>
                </tr>
              </thead>
              <tbody>
                {simulation.years.map((y) => (
                  <tr key={y.year}>
                    <td>{y.year}</td>
                    <td>{y.endDate}</td>
                    <td className={styles.num}>{fmtMoney(y.startValue, ccy)}</td>
                    <td className={styles.num}>{fmtMoney(y.gain, ccy)}</td>
                    <td className={styles.num}>{fmtMoney(y.payout, ccy)}</td>
                    <td className={styles.num}>{fmtMoney(y.endValue, ccy)}</td>
                    <td className={styles.num}>{fmtMoney(y.cumulativePayout, ccy)}</td>
                    <td className={styles.num}>{fmtMoney(y.endValueWithoutPayouts, ccy)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <p className={styles.hint}>
            Compounded once a year from today's Total Value at a constant rate, Cash included at the same rate as
            the Holdings (XIRR measures the Holdings alone); each Payout is taken at the year's end, and a year
            without gain pays nothing. Nominal amounts: no taxes, inflation or
            fees. A what-if only: nothing here changes the Portfolio.
          </p>
        </>
      )}
    </CollapsibleSection>
  )
}
