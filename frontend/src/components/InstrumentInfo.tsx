import type { ReactNode } from 'react'
import { HelpTooltip } from './HelpTooltip'
import {
  marketLabel,
  tradingViewChartUrl,
  type InstrumentDetails,
} from '../domain/ticker/instrumentDetails'
import styles from './InstrumentInfo.module.css'

const MISSING = '—'

/**
 * The search box label of a table of instruments: its search also matches
 * ISIN and TradingView Code (`identifiersOf`), the label names the ISIN to
 * stay short.
 */
export const INSTRUMENT_SEARCH_LABEL = 'Search ticker, name or ISIN'

/**
 * The ⓘ after a name in a table, with a popover: hover shows it, click or tap
 * pins it, an outside click or Escape closes it (`HelpTooltip`).
 */
function InfoIcon({ label, children }: { label: string; children: ReactNode }) {
  return (
    // The glyph is drawn by CSS, so a cell's text stays its name (as read,
    // sorted and searched); the button is named by its aria-label.
    <HelpTooltip ariaLabel={label} glyph="" placement="bottom" iconClassName={styles.icon}>
      <div className={styles.card}>{children}</div>
    </HelpTooltip>
  )
}

function Fact({ term, children }: { term: string; children: ReactNode }) {
  return (
    <>
      <dt>{term}</dt>
      <dd>{children}</dd>
    </>
  )
}

/**
 * An instrument's or Benchmark's ⓘ: its description, Market, ISIN and
 * TradingView Code, the code linking to TradingView's chart of it in a new
 * tab. A fact the market doesn't give shows as "—".
 */
export function InstrumentInfo({
  symbol,
  name,
  details,
}: {
  symbol: string
  name: string | null
  details: InstrumentDetails
}) {
  const { description, market, isin, tradingViewCode } = details
  return (
    <InfoIcon label={`About ${symbol}`}>
      <div className={styles.title}>
        <strong>{symbol}</strong>
        {name && name !== symbol && <span className={styles.muted}> · {name}</span>}
      </div>
      <p className={styles.description}>{description || MISSING}</p>
      <dl className={styles.facts}>
        <Fact term="Market">{market ? marketLabel(market) : MISSING}</Fact>
        <Fact term="ISIN">{isin || MISSING}</Fact>
        <Fact term="TradingView">
          {tradingViewCode ? (
            <a href={tradingViewChartUrl(tradingViewCode)} target="_blank" rel="noopener noreferrer">
              {tradingViewCode} ↗
            </a>
          ) : (
            MISSING
          )}
        </Fact>
      </dl>
    </InfoIcon>
  )
}

/** A Basket's ⓘ: its description and how many members it has. */
export function BasketInfo({
  name,
  description,
  memberCount,
}: {
  name: string
  description: string | null
  memberCount: number
}) {
  return (
    <InfoIcon label={`About ${name}`}>
      <div className={styles.title}>
        <strong>{name}</strong>
      </div>
      <p className={styles.description}>{description || MISSING}</p>
      <dl className={styles.facts}>
        <Fact term="Members">{memberCount}</Fact>
      </dl>
    </InfoIcon>
  )
}
