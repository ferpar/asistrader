/**
 * An API key: one of the user's AI agents, playing Simulations as a Player
 * under the key's name (GLOSSARY.md). The key itself is shown once, when
 * created; after that only its name, scope and dates are readable.
 */
/** What a key may reach. `simulation`: only the Simulation's endpoints. */
export type ApiKeyScope = 'simulation'

export interface ApiKey {
  id: number
  name: string
  scope: ApiKeyScope
  createdAt: Date
  lastUsedAt: Date | null
}

/** A key just created, with the key itself: the only time it is readable. */
export interface CreatedApiKey {
  apiKey: ApiKey
  key: string
}
