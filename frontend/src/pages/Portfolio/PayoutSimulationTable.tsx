import { fmtMoney } from '../../components/portfolio/format'
import { PAYOUT_SIMULATION_YEARS, presentValue, type PayoutSimulation } from '../../domain/portfolio/payoutSimulation'
import styles from './Portfolio.module.css'

const COLUMNS = PAYOUT_SIMULATION_YEARS + 2 // the row names and year 0

/**
 * A Payout Simulation year by year, laid out as the user's spreadsheet: years
 * across, one block without Cash Out and one with it, each with the present
 * value of its first year's income under year 0.
 */
export function PayoutSimulationTable({
  simulation,
  startValue,
  startDate,
  bondRate,
  currency,
}: {
  simulation: PayoutSimulation
  startValue: number
  /** Year 0, YYYY-MM-DD. */
  startDate: string
  /** The 10-year bond's yearly rate as a fraction, or null when there is none to discount at. */
  bondRate: number | null
  currency: string
}) {
  const { years } = simulation
  const first = years[0]
  // A constant income is only worth something when there is a Gain to take it from.
  const pv = (income: number) =>
    bondRate === null || !(first.withoutCashOut.gain > 0) ? null : presentValue(income, bondRate)
  const gainPv = pv(first.withoutCashOut.gain)
  const reinvestedPv = pv(first.withCashOut.reinvestedGain)
  const cashOutPv = pv(first.withCashOut.cashOut)

  const yearsRow = (label: string, start: number | null, values: number[], title?: string) => (
    <tr>
      <th scope="row" className={styles.simulationRow} title={title}>
        {label}
      </th>
      {[start, ...values].map((v, n) => (
        <td key={n} className={styles.num}>
          {v === null ? '—' : fmtMoney(v, currency)}
        </td>
      ))}
    </tr>
  )
  const pvRow = (label: string, value: number | undefined) => (
    <tr>
      <th scope="row" className={styles.simulationRow}>
        {label}
      </th>
      <td className={styles.num}>{value === undefined ? '—' : fmtMoney(value, currency)}</td>
      <td colSpan={PAYOUT_SIMULATION_YEARS} />
    </tr>
  )
  const heading = (text: string, className: string) => (
    <tr className={className}>
      <th scope="rowgroup" className={styles.simulationRow}>
        {text}
      </th>
      <td colSpan={COLUMNS - 1} />
    </tr>
  )
  const pvHeading = heading("PV of the first year's income", styles.simulationPv)

  return (
    <div className={styles.tableWrap}>
      <table className={styles.table} aria-label="Payout Simulation by year">
        <thead>
          <tr>
            <th className={styles.simulationRow} aria-label="Figure" />
            <th className={styles.num} title={startDate}>
              Year 0
            </th>
            {years.map((y) => (
              <th key={y.year} className={styles.num} title={`Ends ${y.endDate}`}>
                Year {y.year}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {heading('Without Cash Out', styles.simulationBlock)}
          {yearsRow('Total Value', startValue, years.map((y) => y.withoutCashOut.totalValue))}
          {yearsRow('Gain', null, years.map((y) => y.withoutCashOut.gain))}
          {pvHeading}
          {pvRow('Perpetual PV', gainPv?.perpetual)}
          {pvRow('Discounted PV', gainPv?.discounted)}
        </tbody>
        <tbody>
          {heading('With Cash Out', styles.simulationBlock)}
          {yearsRow('Cash Out', null, years.map((y) => y.withCashOut.cashOut))}
          {yearsRow('Total Value, before Cash Out', startValue, years.map((y) => y.withCashOut.totalValue))}
          {yearsRow(
            'Reinvested Gain',
            null,
            years.map((y) => y.withCashOut.reinvestedGain),
            "The year's gain minus its Cash Out",
          )}
          {pvHeading}
          {pvRow('Perpetual PV, reinvested', reinvestedPv?.perpetual)}
          {pvRow('Discounted PV, reinvested', reinvestedPv?.discounted)}
          {pvRow('Perpetual PV, cashed out', cashOutPv?.perpetual)}
          {pvRow('Discounted PV, cashed out', cashOutPv?.discounted)}
        </tbody>
      </table>
    </div>
  )
}
