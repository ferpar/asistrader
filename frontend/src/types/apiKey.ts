export interface ApiKeyDTO {
  id: number
  name: string
  scope: string
  created_at: string
  last_used_at: string | null
}

export interface ApiKeyListResponse {
  api_keys: ApiKeyDTO[]
}

export interface ApiKeyCreateRequest {
  name: string
}

export interface ApiKeyCreatedResponse {
  api_key: ApiKeyDTO
  key: string
}
