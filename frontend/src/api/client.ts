import { CLIENT_URL, fetchJson } from './http'
import type { Ciphertext, ExportBundle, KeySlot, ProfileName, PublicKeyBundle } from './types'

/** Local client service (holds the secret keys). */

export function generateKeys(profile: ProfileName, userId?: string): Promise<PublicKeyBundle> {
  return fetchJson<PublicKeyBundle>(`${CLIENT_URL}/keys/generate`, {
    method: 'POST',
    body: JSON.stringify({ profile, user_id: userId ?? null }),
  })
}

export function getPublicKeys(userId?: string): Promise<PublicKeyBundle> {
  const query = userId ? `?user_id=${encodeURIComponent(userId)}` : ''
  return fetchJson<PublicKeyBundle>(`${CLIENT_URL}/keys/public${query}`)
}

export function listKeySlots(): Promise<KeySlot[]> {
  return fetchJson<KeySlot[]>(`${CLIENT_URL}/keys/list`)
}

export function exportKeys(userId?: string): Promise<ExportBundle> {
  return fetchJson<ExportBundle>(`${CLIENT_URL}/keys/export`, {
    method: 'POST',
    body: JSON.stringify({ user_id: userId ?? null }),
  })
}

export function importKeys(
  secretContextB64: string,
  userId?: string,
  profile?: ProfileName,
): Promise<PublicKeyBundle> {
  return fetchJson<PublicKeyBundle>(`${CLIENT_URL}/keys/import`, {
    method: 'POST',
    body: JSON.stringify({
      user_id: userId ?? null,
      profile: profile ?? null,
      secret_context_b64: secretContextB64,
    }),
  })
}

export async function encrypt(values: number[], userId?: string): Promise<Ciphertext> {
  const response = await fetchJson<{ ciphertext_b64: Ciphertext }>(`${CLIENT_URL}/encrypt`, {
    method: 'POST',
    body: JSON.stringify({ values, user_id: userId ?? null }),
  })
  return response.ciphertext_b64
}

export async function decrypt(
  ct: Ciphertext,
  expectedLength?: number,
  userId?: string,
): Promise<number[]> {
  const response = await fetchJson<{ values: number[] }>(`${CLIENT_URL}/decrypt`, {
    method: 'POST',
    body: JSON.stringify({
      ciphertext_b64: ct,
      expected_length: expectedLength,
      user_id: userId ?? null,
    }),
  })
  return response.values
}
