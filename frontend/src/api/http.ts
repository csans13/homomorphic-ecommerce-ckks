const SERVER_URL = import.meta.env.VITE_SERVER_URL ?? 'http://localhost:8000'
const CLIENT_URL = import.meta.env.VITE_CLIENT_URL ?? 'http://localhost:8001'

export { SERVER_URL, CLIENT_URL }

export async function fetchJson<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, {
    ...init,
    headers: { 'Content-Type': 'application/json', ...(init?.headers ?? {}) },
  })
  const text = await response.text()
  if (!response.ok) {
    throw new Error(`${response.status} ${response.statusText}: ${text.slice(0, 300)}`)
  }
  return (text ? JSON.parse(text) : null) as T
}
