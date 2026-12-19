import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { observable } from '@legendapp/state'
import { ContainerProvider } from '../../../container/ContainerContext'
import type { AppContainer } from '../../../container/types'
import { buildTickerIndicators } from '../../../domain/radar/indicatorBuild'
import { marketsOf } from '../../../domain/basket/market'
import type { BasketStyle, RankingRow } from '../../../domain/basket/types'
import { historyOf } from '../../../domain/vigor/testing/fixtures'
import { BasketEditDialog } from '../BasketEditDialog'
import { BasketsPage } from '../BasketsPage'

const STYLES: BasketStyle[] = [
  {
    key: 'growth',
    name: 'Growth',
    driver: 'Future earnings growth',
    sensitivities: ['Capex', 'Innovation', 'Interest rates', 'Liquidity'],
  },
  {
    key: 'defensive',
    name: 'Defensive',
    driver: 'Stability of demand',
    sensitivities: ['Recession', 'Uncertainty', 'Public spending'],
  },
]

const row = (id: number, name: string, kind: 'curated' | 'personal', style: BasketStyle | null): RankingRow => ({
  kind,
  id,
  name,
  memberCount: 1,
  markets: marketsOf(['US']),
  indicators: buildTickerIndicators(`B${id}`, [], null),
  description: null,
  style,
})

beforeEach(() => localStorage.clear())

describe('Style picker in the Basket edit dialog', () => {
  const renderDialog = (initialStyle: BasketStyle['key'] | null, onSubmit = vi.fn().mockResolvedValue(undefined)) => {
    render(
      <BasketEditDialog initialName="Mine" initialStyle={initialStyle} styles={STYLES} onSubmit={onSubmit} onClose={() => {}} />,
    )
    return onSubmit
  }
  const picker = () => screen.getByRole('combobox', { name: 'Style' }) as HTMLSelectElement

  it('offers "No Style" and the five Styles, starting at the Basket\'s own', () => {
    renderDialog('defensive')

    expect(within(picker()).getAllByRole('option').map((o) => o.textContent)).toEqual([
      'No Style',
      'Growth',
      'Defensive',
    ])
    expect(picker().value).toBe('defensive')
    expect(screen.getByText(/Driver: Stability of demand/).textContent).toBe(
      'Driver: Stability of demandSensitivities: Recession, Uncertainty, Public spending',
    )
  })

  it('sets a Style with the name', async () => {
    const onSubmit = renderDialog(null)

    fireEvent.change(picker(), { target: { value: 'growth' } })
    expect(screen.getByText(/Driver: Future earnings growth/)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() => expect(onSubmit).toHaveBeenCalledWith({ name: 'Mine', style: 'growth' }))
  })

  it('clears the Style with "No Style"', async () => {
    const onSubmit = renderDialog('growth')

    fireEvent.change(picker(), { target: { value: '' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() => expect(onSubmit).toHaveBeenCalledWith({ name: 'Mine', style: null }))
  })
})

describe('Editing a Personal Basket from the ranking', () => {
  function renderPage(rows: RankingRow[]) {
    const updateBasket = vi.fn().mockResolvedValue(undefined)
    const container = {
      basketStore: {
        rows$: observable(rows),
        styles$: observable(STYLES),
        loading$: observable(false),
        error$: observable<string | null>(null),
        loadRanking: vi.fn(),
        updateBasket,
      },
      routerStore: { navigate: vi.fn() },
      fundStore: { yearlyTarget$: observable(0.3) },
      vigorRankingStore: {
        load: vi.fn(),
        ranking: () => ({ history: historyOf([], []), loading: false, error: null }),
      },
    } as unknown as AppContainer
    render(
      <ContainerProvider container={container}>
        <BasketsPage basketId={null} />
      </ContainerProvider>,
    )
    return updateBasket
  }
  const rowOf = (name: string) => screen.getByRole('button', { name }).closest('tr')!

  it('opens the edit dialog on a Personal Basket with its name and Style, and saves both', async () => {
    const updateBasket = renderPage([row(1, 'Chips', 'curated', STYLES[0]), row(2, 'Mine', 'personal', STYLES[1])])

    expect(within(rowOf('Chips')).queryByRole('button', { name: 'Edit' })).toBeNull()
    fireEvent.click(within(rowOf('Mine')).getByRole('button', { name: 'Edit' }))
    const dialog = screen.getByRole('dialog', { name: 'Edit Basket' })
    expect((within(dialog).getByRole('textbox', { name: 'Basket name' }) as HTMLInputElement).value).toBe('Mine')
    expect((within(dialog).getByRole('combobox', { name: 'Style' }) as HTMLSelectElement).value).toBe('defensive')

    fireEvent.change(within(dialog).getByRole('combobox', { name: 'Style' }), { target: { value: 'growth' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }))

    await waitFor(() => expect(updateBasket).toHaveBeenCalledWith(2, { name: 'Mine', style: 'growth' }))
    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Edit Basket' })).toBeNull())
  })
})
