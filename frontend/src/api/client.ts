import { CLIENT_URL, fetchJson } from './http'
import type { Ciphertext, ProfileName, PublicKeyBundle } from './types'

/** Local client service (holds the secret key). */

export function generateKeys(profile: ProfileName): Promise<PublicKeyBundle> {
  return fetchJson<PublicKeyBundle>(`${CLIENT_URL}/keys/generate`, {
    method: 'POST',
    body: JSON.stringify({ profile }),
  })
}

export function getPublicKeys(): Promise<PublicKeyBundle> {
  return fetchJson<PublicKeyBundle>(`${CLIENT_URL}/keys/public`)
}

export async function encrypt(values: number[]): Promise<Ciphertext> {
  const response = await fetchJson<{ ciphertext_b64: Ciphertext }>(`${CLIENT_URL}/encrypt`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return response.ciphertext_b64
}

export async function decrypt(ct: Ciphertext, expectedLength?: number): Promise<number[]> {
  const response = await fetchJson<{ values: number[] }>(`${CLIENT_URL}/decrypt`, {
    method: 'POST',
    body: JSON.stringify({ ciphertext_b64: ct, expected_length: expectedLength }),
  })
  return response.values
}
