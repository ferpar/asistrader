export interface ConvictionEntryDTO {
  value: number | null
  set_at: string
}

export interface ConvictionDTO {
  symbol: string
  value: number | null
  set_at: string | null
  history: ConvictionEntryDTO[]
}

export interface ConvictionListResponse {
  convictions: ConvictionDTO[]
}

export interface ConvictionResponse {
  conviction: ConvictionDTO
}

export interface ConvictionSetRequest {
  value: number | null
}
