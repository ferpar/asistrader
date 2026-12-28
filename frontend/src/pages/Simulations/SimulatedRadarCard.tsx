import type { ReactNode } from 'react'
import { RadarCardFrame } from '../../components/radar/RadarCardFrame'
import { RadarCardSections } from '../../components/radar/RadarCardSections'
import { LastCloseValue } from '../../components/radar/LastClose'
import type { SimulatedCard } from '../../domain/simulation/simulatedRadar'
import cardStyles from '../../components/radar/RadarTickerCard.module.css'

interface SimulatedRadarCardProps {
  card: SimulatedCard
  /** Formats a price on the card's basis (the Simulation's currency, or rebased when Blind). */
  fmt: (value: number) => string
  /** The card's choices (Buy, Sell) and an order being composed for it. */
  footer?: ReactNode
}

/**
 * A card of a Simulation's Radar: the server's card in the live Radar's frame
 * and sections (SMA structure, regressions, Momentum, RSI and divergences),
 * without anything about Trades. A Blind card's last close is rebased and
 * undated.
 */
export function SimulatedRadarCard({ card, fmt, footer }: SimulatedRadarCardProps) {
  const { indicators, lastClose } = card
  const price =
    lastClose &&
    (lastClose.date ? (
      <LastCloseValue close={lastClose.close} date={lastClose.date} fmt={fmt} className={cardStyles.price} />
    ) : (
      <span className={cardStyles.price} title="Last Close, rebased: no price level is shown">
        {fmt(lastClose.close)}
      </span>
    ))

  return (
    <RadarCardFrame
      symbol={card.id}
      name={card.name}
      price={price}
      error={indicators.error}
      footer={footer}
      testId={`card-${card.id}`}
    >
      <RadarCardSections
        sma={indicators.sma}
        currentPrice={indicators.currentPrice}
        priceChanges={indicators.priceChanges}
        linearRegression={indicators.linearRegression}
        rsi={indicators.rsi}
        momentum={card.momentum}
        cleanMomentum={card.cleanMomentum}
        fmt={fmt}
      />
    </RadarCardFrame>
  )
}
