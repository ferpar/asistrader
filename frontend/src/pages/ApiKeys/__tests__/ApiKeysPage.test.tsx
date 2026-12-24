import { afterEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { ContainerProvider } from '../../../container/ContainerContext'
import type { AppContainer } from '../../../container/types'
import { ApiKeyStore } from '../../../domain/apiKey/ApiKeyStore'
import { InMemoryApiKeyRepository } from '../../../domain/apiKey/testing/InMemoryApiKeyRepository'
import { ApiKeysPage } from '../ApiKeysPage'

function renderPage(repo = new InMemoryApiKeyRepository()) {
  const container = { apiKeyStore: new ApiKeyStore(repo) } as unknown as AppContainer
  render(
    <ContainerProvider container={container}>
      <ApiKeysPage />
    </ContainerProvider>,
  )
  return repo
}

async function createKey(name: string) {
  fireEvent.change(screen.getByLabelText('Name'), { target: { value: name } })
  fireEvent.click(screen.getByRole('button', { name: 'Create key' }))
  await screen.findByRole('cell', { name })
}

describe('ApiKeysPage', () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('lists the keys with their scope and dates', async () => {
    const repo = new InMemoryApiKeyRepository()
    await repo.createApiKey('Claude')
    renderPage(repo)

    const row = (await screen.findByRole('cell', { name: 'Claude' })).closest('tr') as HTMLElement
    expect(within(row).getByText('simulation')).toBeTruthy()
    expect(within(row).getByText('Never')).toBeTruthy()
  })

  it('shows a new key once, with a copy button, until dismissed', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.assign(navigator, { clipboard: { writeText } })
    renderPage()
    await screen.findByText('No API keys yet.')

    await createKey('Claude')

    expect(screen.getByText('ast_secret-1')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Copy' }))
    expect(writeText).toHaveBeenCalledWith('ast_secret-1')
    await screen.findByRole('button', { name: 'Copied' })

    fireEvent.click(screen.getByRole('button', { name: 'Done' }))
    expect(screen.queryByText('ast_secret-1')).toBeNull()
  })

  it('reports a name already taken', async () => {
    renderPage()
    await screen.findByText('No API keys yet.')
    await createKey('Claude')

    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Claude' } })
    fireEvent.click(screen.getByRole('button', { name: 'Create key' }))

    expect(await screen.findByText("You already have an API key named 'Claude'")).toBeTruthy()
  })

  it('revokes a key after confirmation', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    renderPage()
    await screen.findByText('No API keys yet.')
    await createKey('Claude')

    fireEvent.click(screen.getByRole('button', { name: 'Revoke Claude' }))

    await waitFor(() => expect(screen.queryByRole('cell', { name: 'Claude' })).toBeNull())
  })
})
