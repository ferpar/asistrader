import type { VigorThresholdDTO } from '../../types/vigorThreshold'
import type { VigorThreshold } from './types'

export function mapVigorThreshold(dto: VigorThresholdDTO): VigorThreshold {
  return { base: dto.base === 'average' ? 'average' : 'fixed50', margin: dto.margin }
}

export function toVigorThresholdDTO(threshold: VigorThreshold): VigorThresholdDTO {
  return { base: threshold.base === 'average' ? 'average' : 'fixed_50', margin: threshold.margin }
}
