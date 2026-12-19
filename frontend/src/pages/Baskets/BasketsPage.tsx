import { useEffect, useState } from 'react'
import { observer } from '@legendapp/state/react'
import { useBasketStore, useFundStore, useRouterStore, useTickerStore } from '../../container/ContainerContext'
import { BasketRankingTable, useBasketRankingFilters } from './BasketRankingTable'
import { BasketDetailPage } from './BasketDetailPage'
import { BasketNameDialog } from './BasketNameDialog'
import { BasketEditDialog } from './BasketEditDialog'
import { BasketMembersDialog } from './BasketMembersDialog'
import { BasketImportDialog } from './BasketImportDialog'
import { BcrChart } from './BcrChart'
import type { BasketStyleKey } from '../../domain/basket/types'
import styles from './Baskets.module.css'

interface BasketsPageProps {
  /** The Basket to show, or null for the Basket ranking. */
  basketId: string | null
}

/** The Baskets ranking, or one Basket's detail page. */
export function BasketsPage({ basketId }: BasketsPageProps) {
  if (basketId !== null) {
    const id = Number(basketId)
    if (!Number.isInteger(id) || id <= 0) {
      return (
        <section>
          <h2>Basket not found</h2>
        </section>
      )
    }
    return <BasketDetailPage basketId={id} />
  }
  return <BasketRanking />
}

/** Which Basket dialog is open on the ranking page, if any. */
type Dialog =
  | { type: 'create' }
  | { type: 'import' }
  | { type: 'edit'; id: number; name: string; style: BasketStyleKey | null }
  | { type: 'copy'; id: number; name: string }
  | { type: 'members'; id: number }

const BasketRanking = observer(function BasketRanking() {
  const basketStore = useBasketStore()
  const routerStore = useRouterStore()
  const tickerStore = useTickerStore()
  const yearlyTarget = useFundStore().yearlyTarget$.get()
  const rows = basketStore.rows$.get()
  const loading = basketStore.loading$.get()
  const error = basketStore.error$.get()
  // One filter bar narrows both the table and BCR.
  const filter = useBasketRankingFilters(rows, yearlyTarget)
  // Until the rows load nothing matches: keep BCR whole rather than empty meanwhile.
  const bcrRows = filter.active && rows.length > 0 ? filter.matching : null
  const [dialog, setDialog] = useState<Dialog | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  // Bumped whenever the set of Baskets or their members changes, to re-rank BCR.
  const [bcrVersion, setBcrVersion] = useState(0)
  const rerankBcr = () => setBcrVersion((v) => v + 1)

  useEffect(() => {
    basketStore.loadRanking()
  }, [basketStore])

  const closeDialog = () => setDialog(null)
  // New Baskets and member changes move the indexes: re-measure.
  const closeAndReload = () => {
    setDialog(null)
    basketStore.loadRanking()
    rerankBcr()
  }

  const handleDelete = async (id: number, name: string) => {
    if (!window.confirm(`Delete the Basket "${name}"? Its tickers stay in AsisTrader.`)) return
    setActionError(null)
    try {
      await basketStore.deleteBasket(id)
      rerankBcr()
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'Failed to delete Basket')
    }
  }

  return (
    <section>
      <div className={styles.header}>
        <h2>Baskets</h2>
        {loading && <span className={styles.hint}>Loading…</span>}
        <span className={styles.headerActions}>
          <button type="button" onClick={() => setDialog({ type: 'import' })}>
            Import Basket
          </button>
          <button type="button" onClick={() => setDialog({ type: 'create' })}>
            New Basket
          </button>
        </span>
      </div>
      <p className={styles.hint}>
        Each Basket is measured on its equal-weighted Basket Index (adjusted closes, chained from 100), the same way the
        radar measures tickers. Benchmarks are shown for reference.
      </p>
      {error && <p className={styles.error}>{error}</p>}
      {actionError && <p className={styles.error}>{actionError}</p>}
      <BasketRankingTable
        rows={rows}
        filter={filter}
        onOpen={(id) => routerStore.navigate(`/portfolio/baskets/${id}`)}
        renderActions={(row) =>
          row.kind === 'curated' ? (
            <button type="button" onClick={() => setDialog({ type: 'copy', id: row.id, name: row.name })}>
              Copy
            </button>
          ) : (
            <>
              <button type="button" onClick={() => setDialog({ type: 'members', id: row.id })}>
                Members
              </button>
              <button
                type="button"
                onClick={() => setDialog({ type: 'edit', id: row.id, name: row.name, style: row.style?.key ?? null })}
              >
                Edit
              </button>
              <button type="button" className={styles.danger} onClick={() => handleDelete(row.id, row.name)}>
                Delete
              </button>
            </>
          )
        }
      />
      <BcrChart version={bcrVersion} rows={bcrRows} />

      {dialog?.type === 'create' && (
        <BasketNameDialog
          title="New Personal Basket"
          submitLabel="Create"
          hint="Only you can see your Personal Baskets. Add members next."
          onClose={closeDialog}
          onSubmit={async (name) => {
            const basket = await basketStore.createBasket(name)
            setDialog({ type: 'members', id: basket.id })
          }}
        />
      )}
      {dialog?.type === 'import' && (
        <BasketImportDialog
          onClose={closeDialog}
          onPreview={(text) => basketStore.previewImport(text)}
          onImport={(text, { name, description }) => basketStore.importAsNewBasket(name, description, text)}
          onImported={() => {
            // New instruments may have been created: let the rest of the app see them.
            tickerStore.loadTickers()
            closeAndReload()
          }}
        />
      )}
      {dialog?.type === 'edit' && (
        <BasketEditDialog
          initialName={dialog.name}
          initialStyle={dialog.style}
          styles={basketStore.styles$.get()}
          onClose={closeDialog}
          onSubmit={async (changes) => {
            await basketStore.updateBasket(dialog.id, changes)
            closeDialog()
            rerankBcr()
          }}
        />
      )}
      {dialog?.type === 'copy' && (
        <BasketNameDialog
          title={`Copy ${dialog.name}`}
          submitLabel="Copy"
          initialName={`${dialog.name} (copy)`}
          hint="Creates a Personal Basket with the same members, which you can then edit."
          onClose={closeDialog}
          onSubmit={async (name) => {
            await basketStore.copyBasket(dialog.id, name)
            closeAndReload()
          }}
        />
      )}
      {dialog?.type === 'members' && <BasketMembersDialog basketId={dialog.id} onClose={closeAndReload} />}
    </section>
  )
})
