import type { Benchmark } from '../../domain/benchmark/types'
import type { Basket } from '../../domain/basket/types'
import { swatchBackground } from './RebasedLineChart'
import {
  OVERLAY_COLOR_COUNT,
  basketKey,
  basketOverlayColor,
  indexKey,
  indexOverlayColor,
  isFull,
  isPicked,
  type OverlaySelection,
} from './overlayColors'
import styles from './BenchmarkOverlayToggles.module.css'

const FULL_TITLE = `Up to ${OVERLAY_COLOR_COUNT} overlays at once when colouring by pick order: unpick one to choose another`

function Chip({
  label,
  title,
  on,
  disabled,
  color,
  dashed = false,
  onClick,
}: {
  label: string
  title: string
  on: boolean
  disabled: boolean
  color: string
  dashed?: boolean
  onClick: () => void
}) {
  return (
    <button
      type="button"
      aria-pressed={on}
      disabled={disabled}
      className={`${styles.chip} ${on ? styles.chipOn : ''} ${dashed ? styles.chipDashed : ''}`}
      onClick={onClick}
      title={disabled ? FULL_TITLE : title}
    >
      {on && <span className={styles.chipSwatch} style={{ background: swatchBackground(color, dashed) }} />}
      {label}
    </button>
  )
}

/**
 * Chips above a rebased chart: which indices to overlay and, when `baskets` is
 * given, which Basket Indexes too, each group in its own boxed, tinted panel
 * (Basket chips dashed), plus the "Colour by pick order" toggle. Chip swatches use the same colours as the chart's lines
 * (see `overlayColors`).
 */
export function BenchmarkOverlayToggles({
  benchmarks,
  baskets,
  selection,
  onToggle,
  onByPickOrderChange,
}: {
  benchmarks: Benchmark[]
  baskets?: Basket[]
  selection: OverlaySelection
  onToggle: (key: string) => void
  onByPickOrderChange: (on: boolean) => void
}) {
  const basketList = baskets ?? []
  if (benchmarks.length === 0 && basketList.length === 0) return null
  const full = isFull(selection)
  return (
    <div className={styles.bar}>
      <div className={styles.groups}>
        {benchmarks.length > 0 && (
          <div className={`${styles.panel} ${styles.panelIndices}`} role="group" aria-label="Indices">
            <span className={styles.panelHeading}>Indices</span>
            <div className={styles.chips}>
              {benchmarks.map((b, listIndex) => {
                const on = isPicked(selection, indexKey(b.symbol))
                return (
                  <Chip
                    key={b.symbol}
                    label={b.name ?? b.symbol}
                    title={b.symbol}
                    on={on}
                    disabled={full && !on}
                    color={indexOverlayColor(selection, b.symbol, listIndex)}
                    onClick={() => onToggle(indexKey(b.symbol))}
                  />
                )
              })}
            </div>
          </div>
        )}
        {basketList.length > 0 && (
          <div className={`${styles.panel} ${styles.panelBaskets}`} role="group" aria-label="Baskets">
            <span className={styles.panelHeading}>Baskets</span>
            <div className={styles.chips}>
              {basketList.map((b, listIndex) => {
                const on = isPicked(selection, basketKey(b.id))
                return (
                  <Chip
                    key={b.id}
                    label={b.name}
                    title={`${b.kind === 'curated' ? 'Curated' : 'Personal'} Basket Index`}
                    on={on}
                    disabled={full && !on}
                    color={basketOverlayColor(selection, b.id, listIndex)}
                    dashed
                    onClick={() => onToggle(basketKey(b.id))}
                  />
                )
              })}
            </div>
          </div>
        )}
      </div>
      <label
        className={styles.pickOrder}
        title={`On: overlays take colours in the order you pick them, each its own, up to ${OVERLAY_COLOR_COUNT} at once. Off: each keeps a fixed colour by its place in its list.`}
      >
        <input
          type="checkbox"
          checked={selection.byPickOrder}
          onChange={(e) => onByPickOrderChange(e.target.checked)}
        />
        Colour by pick order
      </label>
    </div>
  )
}
