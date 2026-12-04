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

/** POST /activate */
export interface ActivationPayload {
  user_id: string
  profile: ProfileName
  poly_modulus_degree: number
  coeff_mod_bit_sizes: number[]
  global_scale: number
  public_context_b64: Ciphertext
  balance_ct: Ciphertext
}

export interface BalanceResponse {
  user_id: string
  balance_ct: Ciphertext
}

/** POST /topup */
export interface TopupPayload {
  user_id: string
  amount_ct: Ciphertext
}

/** POST /transact */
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
}

export interface HistoryItem {
  tx_id: string
  meta_ct: Ciphertext
  total_ct: Ciphertext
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
