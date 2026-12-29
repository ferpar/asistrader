import { useMemo, useState } from 'react'
import { CollapsibleSection } from '../../components/CollapsibleSection'
import { Segmented } from '../../components/Segmented'
import { fmtMoney, fmtXirr } from '../../components/portfolio/format'
import {
  CASH_OUT_RULES,
  PAYOUT_SIMULATION_YEARS,
  simulatePayouts,
  type CashOutRule,
  type PayoutSimulation,
} from '../../domain/portfolio/payoutSimulation'
import type { PortfolioSummary } from '../../domain/portfolio/types'
import { usePersistedChoice } from '../../hooks/usePersistedChoice'
import { usePersistedText } from '../../hooks/usePersistedText'
import { fmtDate } from './format'
import { PayoutSimulationChart } from './PayoutSimulationChart'
import { PayoutSimulationTable } from './PayoutSimulationTable'
import styles from './Portfolio.module.css'

const DEFAULT_PAYOUT_RATIO_PCT = '60'
const DEFAULT_BOND_RATE_PCT = '4'

const RULE_OPTIONS: readonly (readonly [CashOutRule, string])[] = [
  ['flat', 'Same every year'],
  ['share', "Share of each year's gain"],
]

/**
 * Above this (10,000%, where `fmtXirr` stops showing figures) an XIRR is the
 * blow-up of a young Portfolio, not a rate to compound for ten years: it is
 * not prefilled.
 */
const MAX_PREFILLED_RATE = 100

/** A number as input text with two decimals at most, without float noise ("12.34"). */
const toInputText = (value: number) => String(Number(value.toFixed(2)))

/** The typed number, or null when there is none. */
function parseNumber(text: string): number | null {
  if (text.trim() === '') return null
  const value = Number(text)
  return Number.isFinite(value) ? value : null
}

/** The typed amount, or null when it is not above 0. */
function parseInvestment(text: string): number | null {
  const value = parseNumber(text)
  return value !== null && value > 0 ? value : null
}

/** The typed rate as a fraction, or null when it is not a usable rate (above −100%). */
function parseRate(text: string): number | null {
  const pct = parseNumber(text)
  return pct !== null && pct > -100 ? pct / 100 : null
}

/** The typed bond rate as a fraction, or null when it is not above 0%. */
function parseBondRate(text: string): number | null {
  const pct = parseNumber(text)
  return pct !== null && pct > 0 ? pct / 100 : null
}

const isBondRate = (text: string) => parseBondRate(text) !== null

const isPayoutRatio = (text: string) => {
  const pct = parseNumber(text)
  return pct !== null && pct >= 0 && pct <= 100
}

/**
 * The Payout Simulation: the Portfolio's Total Value (or an amount the user
 * types) compounded yearly for ten years at its XIRR (or a rate the user
 * types), cashing out the Payout Ratio of the first year's Gain every year, or
 * of each year's own, beside the same compounding without Cash Out.
 * A what-if: nothing changes the Portfolio. The browser remembers the bond
 * rate, the Payout Ratio and the rule; the amount and the rate always start
 * from the Portfolio's.
 */
export function PayoutSimulationSection({ summary }: { summary: PortfolioSummary }) {
  const ccy = summary.currency
  const xirr = summary.xirr
  const prefilledRate = xirr !== null && xirr <= MAX_PREFILLED_RATE ? xirr : null
  const totalValue = summary.totalValue.toNumber()
  // null follows the Portfolio (also when the summary reloads); text is the user's own.
  const [investmentOverride, setInvestmentOverride] = useState<string | null>(null)
  const [rateOverride, setRateOverride] = useState<string | null>(null)
  const investmentText = investmentOverride ?? toInputText(totalValue)
  const rateText = rateOverride ?? (prefilledRate === null ? '' : toInputText(prefilledRate * 100))

  const [bondRateText, setBondRateText] = usePersistedText('payout-simulation:bond-rate', DEFAULT_BOND_RATE_PCT, isBondRate)
  const [payoutRatioText, setPayoutRatioText] = usePersistedText(
    'payout-simulation:payout-ratio',
    DEFAULT_PAYOUT_RATIO_PCT,
    isPayoutRatio,
  )
  const [cashOutRule, setCashOutRule] = usePersistedChoice('payout-simulation:cash-out-rule', CASH_OUT_RULES, 'flat')

  const investment = parseInvestment(investmentText)
  const rate = parseRate(rateText)
  const bondRate = parseBondRate(bondRateText)
  const simulation = useMemo(
    () =>
      investment === null || rate === null
        ? null
        : simulatePayouts({
            startValue: investment,
            rate,
            payoutRatio: Number(payoutRatioText) / 100,
            cashOutRule,
            start: summary.asOf,
          }),
    [investment, rate, payoutRatioText, cashOutRule, summary.asOf],
  )

  return (
    <CollapsibleSection title="Payout Simulation" persistKey="portfolio-payout-simulation" defaultExpanded={false}>
      <div className={`${styles.sectionSettings} ${styles.simulationInputs}`}>
        <label className={styles.homeMarket} title="The amount to compound; the Portfolio's Total Value unless you type another">
          Investment
          <input
            type="number"
            className={`${styles.yearlyTarget} ${styles.simulationAmount}`}
            value={investmentText}
            min="0"
            step="any"
            onChange={(e) => setInvestmentOverride(e.target.value)}
            aria-label={`Investment in ${ccy}`}
          />
          {ccy}
        </label>
        {investmentOverride === null ? (
          <span className={styles.hint}>The Portfolio's Total Value</span>
        ) : (
          <button type="button" className={styles.link} onClick={() => setInvestmentOverride(null)}>
            Use Total Value ({fmtMoney(totalValue, ccy)})
          </button>
        )}
        <label className={styles.homeMarket} title="The yearly rate the investment compounds at; the Portfolio's XIRR unless you type another">
          Yearly rate
          <input
            type="number"
            className={styles.yearlyTarget}
            value={rateText}
            step="any"
            onChange={(e) => setRateOverride(e.target.value)}
            aria-label="Yearly rate in percent"
          />
          %
        </label>
        {prefilledRate !== null &&
          (rateOverride === null ? (
            <span className={styles.hint}>The Portfolio's XIRR</span>
          ) : (
            <button type="button" className={styles.link} onClick={() => setRateOverride(null)}>
              Use XIRR ({fmtXirr(prefilledRate)})
            </button>
          ))}
        <label className={styles.homeMarket} title="The yearly yield of a 10-year government bond, which the present values are discounted at">
          10Y bond
          <input
            type="number"
            className={styles.yearlyTarget}
            value={bondRateText}
            min="0"
            step="any"
            onChange={(e) => setBondRateText(e.target.value)}
            aria-label="10-year bond rate in percent"
          />
          %
        </label>
      </div>
      <div className={`${styles.sectionSettings} ${styles.simulationInputs}`}>
        <label className={styles.homeMarket} title="The share of the gain cashed out; the rest is reinvested">
          Payout Ratio
          <input
            type="range"
            min="0"
            max="100"
            step="5"
            value={payoutRatioText}
            onChange={(e) => setPayoutRatioText(e.target.value)}
            aria-label="Payout Ratio in percent"
          />
          <span className={styles.payoutRatioValue}>{payoutRatioText}%</span>
        </label>
        <Segmented label="Cash Out" options={RULE_OPTIONS} value={cashOutRule} onChange={setCashOutRule} />
      </div>

      {simulation === null || investment === null ? (
        <p className={styles.hint}>
          {investment === null
            ? 'Type an investment above 0 to simulate.'
            : rateOverride !== null
              ? 'Type a yearly rate above −100% to simulate.'
              : xirr === null
                ? 'This Portfolio has no XIRR to start from. Type a yearly rate to simulate.'
                : `The Portfolio's XIRR (${fmtXirr(xirr)}) is too extreme to compound, as happens while a Portfolio is young. Type a yearly rate to simulate.`}
        </p>
      ) : (
        <Results
          simulation={simulation}
          startValue={investment}
          startDate={fmtDate(summary.asOf)}
          cashOutRule={cashOutRule}
          bondRate={bondRate}
          currency={ccy}
        />
      )}
    </CollapsibleSection>
  )
}

function Results({
  simulation,
  startValue,
  startDate,
  cashOutRule,
  bondRate,
  currency,
}: {
  simulation: PayoutSimulation
  startValue: number
  /** Year 0, YYYY-MM-DD. */
  startDate: string
  cashOutRule: CashOutRule
  bondRate: number | null
  currency: string
}) {
  const money = (value: number) => fmtMoney(value, currency)
  const { gain, cashOut } = simulation.years[0].withCashOut
  const lastCashOut = simulation.years[PAYOUT_SIMULATION_YEARS - 1].withCashOut.cashOut
  // Under the share rule the Cash Out changes every year: these are the first year's.
  const when = cashOutRule === 'flat' ? '' : ', year 1'

  return (
    <>
      <div className={`${styles.sectionSettings} ${styles.simulationInputs}`}>
        <Figure label="Return per year" value={money(gain)} title="Investment × yearly rate: the first year's gain" />
        <Figure label={`Cash Out per month${when}`} value={money(cashOut / 12)} />
        <Figure label={`Cash Out per year${when}`} value={money(cashOut)} />
      </div>

      <div className={styles.kpis}>
        <Kpi label={`Cashed out in ${PAYOUT_SIMULATION_YEARS} years`} value={money(simulation.totalCashOut)} />
        <Kpi label={`Left after ${PAYOUT_SIMULATION_YEARS} years`} value={money(simulation.finalValue)} />
        <Kpi label="Without Cash Out" value={money(simulation.finalValueWithoutCashOut)} />
      </div>

      <PayoutSimulationTable
        simulation={simulation}
        startValue={startValue}
        startDate={startDate}
        bondRate={bondRate}
        currency={currency}
      />

      <div className={styles.simulationChart}>
        <PayoutSimulationChart
          simulation={simulation}
          startValue={startValue}
          startDate={startDate}
          currency={currency}
        />
      </div>

      <p className={styles.hint}>
        {lastCashOut > 0 &&
          `Each year's Total Value is stated before that year's Cash Out, so what is left after ${PAYOUT_SIMULATION_YEARS} years is year ${PAYOUT_SIMULATION_YEARS}'s Total Value less its ${money(lastCashOut)} Cash Out. `}
        {bondRate === null
          ? 'Type a 10Y bond rate above 0% to see the present values. '
          : `The present values take the first year's income as constant, received for ever (perpetual) or for ${PAYOUT_SIMULATION_YEARS} years (discounted), at the 10Y bond's rate. `}
        Compounded once a year at a constant rate, Cash included at the same rate as the Holdings (XIRR measures the
        Holdings alone). Nominal amounts: no taxes, inflation or fees. A what-if only: nothing here changes the
        Portfolio.
      </p>
    </>
  )
}

/** A figure calculated from the inputs, beside them. */
function Figure({ label, value, title }: { label: string; value: string; title?: string }) {
  return (
    <span className={styles.homeMarket} title={title}>
      {label} <strong className={styles.simulationFigure}>{value}</strong>
    </span>
  )
}

function Kpi({ label, value }: { label: string; value: string }) {
  return (
    <div className={styles.kpi}>
      <span className={styles.kpiLabel}>{label}</span>
      <span className={styles.kpiValue}>{value}</span>
    </div>
  )
}
