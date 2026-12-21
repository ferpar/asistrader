import type { VigorThresholdDTO } from '../../types/vigorThreshold'
import { buildHeaders, failure } from '../shared/httpHelpers'
import type { IVigorThresholdRepository, VigorThresholdScope } from './IVigorThresholdRepository'
import { mapVigorThreshold, toVigorThresholdDTO } from './mappers'
import type { VigorThreshold } from './types'

const path = (scope: VigorThresholdScope) =>
  `/api/${scope.kind === 'portfolio' ? 'portfolios' : 'baskets'}/${scope.id}/vigor-threshold`

export class HttpVigorThresholdRepository implements IVigorThresholdRepository {
  constructor(
    private readonly baseUrl: string,
    private readonly getToken: () => string | null,
  ) {}

  async fetchThreshold(scope: VigorThresholdScope): Promise<VigorThreshold> {
    const response = await fetch(`${this.baseUrl}${path(scope)}`, { headers: buildHeaders(this.getToken) })
    if (!response.ok) throw await failure(response, 'Failed to load the Vigor Threshold')
    return mapVigorThreshold((await response.json()) as VigorThresholdDTO)
  }

  async setThreshold(scope: VigorThresholdScope, threshold: VigorThreshold): Promise<VigorThreshold> {
    const response = await fetch(`${this.baseUrl}${path(scope)}`, {
      method: 'PUT',
      headers: buildHeaders(this.getToken, true),
      body: JSON.stringify(toVigorThresholdDTO(threshold)),
    })
    if (!response.ok) throw await failure(response, 'Failed to save the Vigor Threshold')
    return mapVigorThreshold((await response.json()) as VigorThresholdDTO)
  }
}
