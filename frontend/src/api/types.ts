export type Ciphertext = string
export type ProfileName = 'A' | 'B'

/** POST /keys/generate, GET /keys/public */
export interface PublicKeyBundle {
  profile: ProfileName
  poly_modulus_degree: number
  coeff_mod_bit_sizes: number[]
  global_scale: number
  fallback_used: boolean
  public_context_b64: Ciphertext
}

// POST /keys/export: termasuk secret key, jadi tidak dikirim ke store server.
export interface ExportBundle extends PublicKeyBundle {
  user_id: string | null
  secret_context_b64: Ciphertext
}

// GET /keys/list: 1 secret context per user_id di client service
export interface KeySlot {
  user_id: string
  profile: ProfileName
  poly_modulus_degree: number
}

export interface KeyGenerationJob {
  job_id: string
  status: 'queued' | 'running' | 'completed' | 'failed'
  stage: string
  detail?: string | null
  bundle?: PublicKeyBundle | null
}

// POST /activate
export interface ActivationPayload {
  user_id: string
  profile: ProfileName
  poly_modulus_degree: number
  coeff_mod_bit_sizes: number[]
  global_scale: number
  public_context_b64: Ciphertext
  balance_ct: Ciphertext
}

export interface ActivationResponse {
  user_id: string
  status?: string
  profile?: string
  balance_ct: Ciphertext
  activated_at?: string
}

export interface BalanceResponse {
  user_id: string
  balance_ct: Ciphertext
  version?: number
  updated_at?: string
}

// POST /topup
export interface TopupPayload {
  user_id: string
  amount_ct: Ciphertext
}

export interface TopupResponse extends BalanceResponse {
  eval_timing_ms?: Record<string, number>
}

export interface MultiplyPayload {
  user_id: string
  left_ct: Ciphertext
  right_ct: Ciphertext
}

export interface CiphertextInfo {
  slots: number
  poly_modulus_degree: number
  coeff_modulus_size: number
  ciphertext_poly_size: number
  scale: number
}

export interface MultiplyResponse {
  user_id: string
  result_ct: Ciphertext
  left_info: CiphertextInfo
  right_info: CiphertextInfo
  result_info: CiphertextInfo
  eval_timing_ms: number
}

// POST /transact
export interface TransactPayload {
  user_id: string
  product_id: string
  discount_code: string | null
  quantity_ct: Ciphertext
  meta_ct: Ciphertext
}

export interface TransactResponse {
  tx_id: string
  total_ct: Ciphertext
  balance_ct: Ciphertext
  user_seq?: number
  eval_timing_ms?: Record<string, number>
}

export interface HistoryItem {
  tx_id: string
  meta_ct: Ciphertext
  total_ct: Ciphertext
  user_seq?: number
  created_at?: string
}

export interface CatalogDiscount {
  code: string
  numeric_id: number
  percent: number
  amount: number
}

export interface CatalogProduct {
  product_id: string
  numeric_id: number
  name: string
  unit_price: number
  discount_codes: CatalogDiscount[]
}

export interface Exchange {
  label: string
  request: unknown
  response: unknown
}
