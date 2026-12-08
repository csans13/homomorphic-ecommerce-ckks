import { afterEach, describe, expect, it, vi } from 'vitest'
import { fetchJson } from './http'

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('fetchJson', () => {
  it('sends JSON headers and parses a successful response', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ ready: true }), { status: 200 }),
    )
    vi.stubGlobal('fetch', fetchMock)

    await expect(
      fetchJson<{ ready: boolean }>('/health', {
        headers: { Authorization: 'Bearer test-token' },
      }),
    ).resolves.toEqual({ ready: true })

    expect(fetchMock).toHaveBeenCalledWith('/health', {
      headers: {
        'Content-Type': 'application/json',
        Authorization: 'Bearer test-token',
      },
    })
  })

  it('includes the HTTP status and response body in errors', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        new Response('invalid payload', { status: 400, statusText: 'Bad Request' }),
      ),
    )

    await expect(fetchJson('/activate')).rejects.toThrow(
      '400 Bad Request: invalid payload',
    )
  })
})
