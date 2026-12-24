import type { ReactNode } from 'react'
import { RadarCardSections } from '../../components/radar/RadarCardSections'
import { LastCloseValue } from '../../components/radar/LastClose'
import type { SimulatedCard } from '../../domain/simulation/simulatedRadar'
import cardStyles from '../../components/radar/RadarTickerCard.module.css'

interface SimulatedRadarCardProps {
  card: SimulatedCard
  /** Formats a price on the card's basis (the Simulation's currency, or rebased when Blind). */
  fmt: (value: number) => string
  /** The card's choices (Buy, Sell), drawn in its footer. */
  footer?: ReactNode
  /** An order being composed for it, under the footer. */
  order?: ReactNode
}

/**
 * A card of a Simulation's Radar: the server's card drawn with the live
 * Radar's sections (SMA structure, regressions, Momentum, RSI and
 * divergences), without anything about Trades. A Blind card's last close is
 * rebased and undated.
 */
export function SimulatedRadarCard({ card, fmt, footer, order }: SimulatedRadarCardProps) {
  const { indicators, lastClose } = card
  const header = (
    <div className={cardStyles.cardHeader}>
      <div className={cardStyles.symbolGroup}>
        <span className={cardStyles.symbol}>{card.id}</span>
        {card.name && <span className={cardStyles.tickerName}>{card.name}</span>}
        {!indicators.error &&
          lastClose &&
          (lastClose.date ? (
            <LastCloseValue close={lastClose.close} date={lastClose.date} fmt={fmt} className={cardStyles.price} />
          ) : (
            <span className={cardStyles.price} title="Last Close, rebased: no price level is shown">
              {fmt(lastClose.close)}
            </span>
          ))}
      </div>
    </div>
  )

  if (indicators.error) {
    return (
      <div className={`${cardStyles.card} ${cardStyles.cardError}`} data-testid={`card-${card.id}`}>
        {header}
        <div className={cardStyles.errorMsg}>{indicators.error}</div>
      </div>
    )
  }

  return (
    <div className={cardStyles.card} data-testid={`card-${card.id}`}>
      {header}
      <RadarCardSections
        sma={indicators.sma}
        currentPrice={indicators.currentPrice}
        priceChanges={indicators.priceChanges}
        linearRegression={indicators.linearRegression}
        rsi={indicators.rsi}
        momentum={card.hasMomentum ? indicators.momentum : null}
        fmt={fmt}
      />
      {footer}
      {order}
    </div>
  )
}
