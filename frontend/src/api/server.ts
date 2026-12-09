import { SERVER_URL, fetchJson } from './http'
import type {
  ActivationPayload,
  ActivationResponse,
  BalanceResponse,
  CatalogProduct,
  HistoryItem,
  MultiplyPayload,
  MultiplyResponse,
  TopupPayload,
  TopupResponse,
  TransactPayload,
  TransactResponse,
} from './types'

/** Store server (public artifacts + ciphertexts only). */

type Raw = Record<string, unknown>

function normalizeTx(raw: Raw): HistoryItem {
  return {
    tx_id: String(raw.tx_id ?? raw.transaction_id ?? ''),
    meta_ct: String(raw.meta_ct ?? raw.metadata_ct ?? ''),
    total_ct: String(raw.total_ct ?? raw.total_bill_ct ?? ''),
    user_seq: typeof raw.user_seq === 'number' ? raw.user_seq : undefined,
    created_at: typeof raw.created_at === 'string' ? raw.created_at : undefined,
  }
}

export function activate(payload: ActivationPayload): Promise<ActivationResponse | null> {
  return fetchJson<ActivationResponse | null>(`${SERVER_URL}/activate`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export function getBalance(userId: string): Promise<BalanceResponse | null> {
  return fetchJson<BalanceResponse | null>(`${SERVER_URL}/balance/${encodeURIComponent(userId)}`)
}

export function topup(payload: TopupPayload): Promise<TopupResponse | null> {
  return fetchJson<TopupResponse | null>(`${SERVER_URL}/topup`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export function multiply(payload: MultiplyPayload): Promise<MultiplyResponse> {
  return fetchJson<MultiplyResponse>(`${SERVER_URL}/multiply`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export function transact(payload: TransactPayload): Promise<TransactResponse | null> {
  return fetchJson<TransactResponse | null>(`${SERVER_URL}/transact`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function getTransactions(userId: string): Promise<HistoryItem[]> {
  const raw = await fetchJson<Raw[] | { transactions?: Raw[] } | null>(
    `${SERVER_URL}/transactions/${encodeURIComponent(userId)}`,
  )
  if (!raw) return []
  const rows = Array.isArray(raw) ? raw : (raw.transactions ?? [])
  return rows.map(normalizeTx)
}

export function getCatalog(): Promise<CatalogProduct[]> {
  return fetchJson<CatalogProduct[]>(`${SERVER_URL}/catalog`)
}
