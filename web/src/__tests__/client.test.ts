import { describe, expect, it, vi } from 'vitest'
import { ApiError, ContextdClient } from '@/api/client'

describe('ContextdClient', () => {
  it('injects Authorization Bearer token and serializes cursor params', async () => {
    const fetchMock = vi.fn(async (_url: RequestInfo | URL, _init?: RequestInit) => {
      return new Response(JSON.stringify({ items: [], next_cursor: null }), { status: 200 })
    })
    const client = new ContextdClient(() => 'ctx-test-key', '', fetchMock)

    await client.listDocuments(10, 'cursor_abc')

    expect(fetchMock).toHaveBeenCalledTimes(1)
    const call = fetchMock.mock.calls[0]
    expect(call?.[0]).toBe('/v1/documents?limit=10&cursor=cursor_abc')
    const headers = call?.[1]?.headers as Record<string, string>
    expect(headers['Authorization']).toBe('Bearer ctx-test-key')
  })

  it('handles 204 No Content on deleteDocument', async () => {
    const fetchMock = vi.fn(async () => new Response(null, { status: 204 }))
    const client = new ContextdClient(() => 'k', '', fetchMock)
    await expect(client.deleteDocument('doc-1')).resolves.toBeUndefined()
  })

  it('throws ApiError on 401 and 422 responses', async () => {
    const client401 = new ContextdClient(
      () => 'bad',
      '',
      vi.fn(async () => new Response(JSON.stringify({ detail: 'Invalid API key' }), { status: 401 })),
    )
    await expect(client401.listDocuments()).rejects.toMatchObject({
      name: 'ApiError',
      status: 401,
    })

    const client422 = new ContextdClient(
      () => 'ok',
      '',
      vi.fn(async () => new Response(JSON.stringify({ detail: 'Invalid cursor' }), { status: 422 })),
    )
    await expect(client422.listTraces(20, 'bad')).rejects.toBeInstanceOf(ApiError)
  })
})
