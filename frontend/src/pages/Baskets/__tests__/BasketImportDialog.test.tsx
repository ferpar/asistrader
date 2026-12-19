import { describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import type { Basket, BasketImportEntry, BasketImportOutcome, BasketImportPreview } from '../../../domain/basket/types'
import { BasketImportDialog } from '../BasketImportDialog'

function entry(overrides: Partial<BasketImportEntry>): BasketImportEntry {
  return {
    input: 'NVDA',
    status: 'ok',
    symbol: 'NVDA',
    name: 'NVIDIA',
    market: 'US',
    isNew: false,
    candidates: [],
    reason: null,
    ...overrides,
  }
}

const ready: BasketImportPreview = {
  entries: [
    entry({ input: 'NASDAQ:NVDA' }),
    entry({ input: 'BME:SAN', symbol: 'SAN.MC', name: 'Santander', market: 'ES', isNew: true }),
    entry({ input: 'MSFT', symbol: 'MSFT', name: 'Microsoft', status: 'duplicate', reason: 'Already in the Basket' }),
  ],
  toAdd: 2,
  skipped: 1,
  blocked: 0,
}

const blocked: BasketImportPreview = {
  entries: [
    entry({ input: 'NVDA' }),
    entry({ input: 'EURONEXT:MT', status: 'ambiguous', symbol: null, name: null, market: null, candidates: ['MT.AS', 'MT.PA'] }),
    entry({ input: 'NOPE', status: 'unknown', symbol: null, name: null, market: null, reason: 'No instrument has the symbol NOPE' }),
  ],
  toAdd: 1,
  skipped: 0,
  blocked: 2,
}

const basket: Basket = {
  id: 7,
  kind: 'personal',
  name: 'Imported',
  description: null,
  style: null,
  slug: null,
  members: ['MSFT', 'NVDA', 'SAN.MC'],
  memberMarkets: {},
}

function outcome(preview: BasketImportPreview, imported: Basket | null): BasketImportOutcome {
  return { ...preview, added: imported ? preview.toAdd : 0, basket: imported }
}

function typeList(text: string) {
  fireEvent.change(screen.getByLabelText('Symbols or TradingView Codes'), { target: { value: text } })
}

describe('BasketImportDialog', () => {
  it('previews each entry before anything is imported, then imports on confirmation', async () => {
    const onPreview = vi.fn().mockResolvedValue(ready)
    const onImport = vi.fn().mockResolvedValue(outcome(ready, basket))
    const onImported = vi.fn()
    render(
      <BasketImportDialog into="Mine" onPreview={onPreview} onImport={onImport} onImported={onImported} onClose={vi.fn()} />,
    )

    typeList('NASDAQ:NVDA, BME:SAN\nMSFT')
    fireEvent.click(screen.getByRole('button', { name: 'Preview' }))

    expect(await screen.findByText('2 to add · 1 skipped')).toBeTruthy()
    expect(onPreview).toHaveBeenCalledWith('NASDAQ:NVDA, BME:SAN\nMSFT')
    expect(screen.getByText('Santander')).toBeTruthy()
    expect(screen.getByText('ES')).toBeTruthy()
    expect(screen.getByText('Add (new instrument)')).toBeTruthy()
    expect(screen.getByText('Skip: Already in the Basket')).toBeTruthy()
    expect(onImport).not.toHaveBeenCalled()

    fireEvent.click(screen.getByRole('button', { name: 'Import 2' }))

    await waitFor(() => expect(onImported).toHaveBeenCalledWith(outcome(ready, basket)))
    expect(onImport).toHaveBeenCalledWith('NASDAQ:NVDA, BME:SAN\nMSFT', { name: '', description: null })
  })

  it('flags unresolved entries and refuses to import while any is left', async () => {
    const onImport = vi.fn()
    render(
      <BasketImportDialog
        into="Mine"
        onPreview={vi.fn().mockResolvedValue(blocked)}
        onImport={onImport}
        onImported={vi.fn()}
        onClose={vi.fn()}
      />,
    )

    typeList('NVDA EURONEXT:MT NOPE')
    fireEvent.click(screen.getByRole('button', { name: 'Preview' }))

    expect(await screen.findByText('1 to add · 2 unresolved')).toBeTruthy()
    expect(screen.getByText('Ambiguous: MT.AS, MT.PA')).toBeTruthy()
    expect(screen.getByText('No instrument has the symbol NOPE')).toBeTruthy()
    const importButton = screen.getByRole('button', { name: 'Import 1' }) as HTMLButtonElement
    expect(importButton.disabled).toBe(true)
  })

  it('drops the preview when the text changes, so only what was previewed is imported', async () => {
    render(
      <BasketImportDialog
        into="Mine"
        onPreview={vi.fn().mockResolvedValue(ready)}
        onImport={vi.fn()}
        onImported={vi.fn()}
        onClose={vi.fn()}
      />,
    )

    typeList('NASDAQ:NVDA')
    fireEvent.click(screen.getByRole('button', { name: 'Preview' }))
    await screen.findByText('2 to add · 1 skipped')
    typeList('NASDAQ:NVDA AAPL')

    expect(screen.queryByRole('button', { name: 'Import 2' })).toBeNull()
  })

  it('creates a new Basket with the given name and description', async () => {
    const onImport = vi.fn().mockResolvedValue(outcome(ready, basket))
    render(
      <BasketImportDialog onPreview={vi.fn().mockResolvedValue(ready)} onImport={onImport} onImported={vi.fn()} onClose={vi.fn()} />,
    )

    typeList('NASDAQ:NVDA BME:SAN')
    fireEvent.click(screen.getByRole('button', { name: 'Preview' }))
    const create = (await screen.findByRole('button', { name: 'Create with 2' })) as HTMLButtonElement
    expect(create.disabled).toBe(true) // no name yet

    fireEvent.change(screen.getByLabelText('Basket name'), { target: { value: ' Imported ' } })
    fireEvent.change(screen.getByLabelText('Description'), { target: { value: 'From TradingView' } })
    fireEvent.click(create)

    await waitFor(() =>
      expect(onImport).toHaveBeenCalledWith('NASDAQ:NVDA BME:SAN', { name: 'Imported', description: 'From TradingView' }),
    )
  })

  it('shows what blocks the import when it is refused on confirmation', async () => {
    const onImported = vi.fn()
    render(
      <BasketImportDialog
        into="Mine"
        onPreview={vi.fn().mockResolvedValue(ready)}
        onImport={vi.fn().mockResolvedValue(outcome(blocked, null))}
        onImported={onImported}
        onClose={vi.fn()}
      />,
    )

    typeList('NVDA EURONEXT:MT NOPE')
    fireEvent.click(screen.getByRole('button', { name: 'Preview' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Import 2' }))

    expect(await screen.findByText(/Nothing imported/)).toBeTruthy()
    expect(screen.getByText('Ambiguous: MT.AS, MT.PA')).toBeTruthy()
    expect(onImported).not.toHaveBeenCalled()
  })

  it('loads the list from a file', async () => {
    const onPreview = vi.fn().mockResolvedValue(ready)
    render(<BasketImportDialog into="Mine" onPreview={onPreview} onImport={vi.fn()} onImported={vi.fn()} onClose={vi.fn()} />)

    const file = new File(['###Tech,NASDAQ:NVDA,BME:SAN'], 'watchlist.txt', { type: 'text/plain' })
    // jsdom's File has no text().
    Object.defineProperty(file, 'text', { value: () => Promise.resolve('###Tech,NASDAQ:NVDA,BME:SAN') })
    fireEvent.change(screen.getByLabelText('Import file'), { target: { files: [file] } })
    await waitFor(() =>
      expect((screen.getByLabelText('Symbols or TradingView Codes') as HTMLTextAreaElement).value).toBe(
        '###Tech,NASDAQ:NVDA,BME:SAN',
      ),
    )
    fireEvent.click(screen.getByRole('button', { name: 'Preview' }))

    await waitFor(() => expect(onPreview).toHaveBeenCalledWith('###Tech,NASDAQ:NVDA,BME:SAN'))
  })
})
