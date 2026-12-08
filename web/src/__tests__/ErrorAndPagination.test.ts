import { createPinia, setActivePinia } from 'pinia'
import { mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError, ContextdClient, type ContextdApi } from '@/api/client'
import DocumentsView from '@/views/DocumentsView.vue'
import TracesView from '@/views/TracesView.vue'

function makeApi(override?: Partial<ContextdApi>): ContextdApi {
  return {
    readyz: vi.fn(),
    listDocuments: vi.fn(async () => ({ items: [], next_cursor: null })),
    createDocument: vi.fn(),
    getDocumentChunks: vi.fn(),
    deleteDocument: vi.fn(),
    retrieve: vi.fn(),
    listTraces: vi.fn(async () => ({ items: [], next_cursor: null })),
    getTrace: vi.fn(),
    listDiagnosticReports: vi.fn(),
    getDiagnosticReport: vi.fn(),
    runDiagnostics: vi.fn(),
    ...override,
  }
}

describe('ContextdClient & Views error/pagination boundaries', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
  })

  it('maps network failure to ApiError(0) and formats 401 cleanly', async () => {
    const netClient = new ContextdClient(
      () => 'k',
      '',
      async () => {
        throw new TypeError('Failed to fetch')
      },
    )
    await expect(netClient.readyz()).rejects.toMatchObject({
      name: 'ApiError',
      status: 0,
    })

    const unauthClient = new ContextdClient(
      () => 'bad',
      '',
      async () => new Response(JSON.stringify({ detail: 'Invalid API key' }), { status: 401 }),
    )
    await expect(unauthClient.listDocuments()).rejects.toBeInstanceOf(ApiError)
    await expect(unauthClient.listDocuments()).rejects.toThrow('鉴权失败 (401)')
  })

  it('shows 401 alert, empty state, and cursor pagination on DocumentsView', async () => {
    const errApi = makeApi({
      listDocuments: vi.fn(async () => {
        throw new ApiError(401, 'Invalid API key')
      }),
    })
    const errWrap = mount(DocumentsView, { props: { api: errApi } })
    await vi.waitFor(() => {
      expect(errWrap.get('[role="alert"]').text()).toContain('401')
    })

    const emptyWrap = mount(DocumentsView, { props: { api: makeApi() } })
    await vi.waitFor(() => {
      expect(emptyWrap.text()).toContain('暂无文档')
    })

    const listDocuments = vi
      .fn()
      .mockResolvedValueOnce({
        items: [
          {
            doc_id: 'd1',
            source_path: 'a.md',
            content_hash: 'aaaa1111bbbb',
            metadata: {},
            created_at: '2026-12-08T00:00:00Z',
            updated_at: '2026-12-08T00:00:00Z',
          },
        ],
        next_cursor: 'c2',
      })
      .mockResolvedValueOnce({
        items: [
          {
            doc_id: 'd2',
            source_path: 'b.md',
            content_hash: 'cccc2222dddd',
            metadata: {},
            created_at: '2026-12-08T00:00:00Z',
            updated_at: '2026-12-08T00:00:00Z',
          },
        ],
        next_cursor: null,
      })

    const pageWrap = mount(DocumentsView, { props: { api: makeApi({ listDocuments }) } })
    await vi.waitFor(() => {
      expect(pageWrap.text()).toContain('a.md')
    })
    const nextBtn = pageWrap.findAll('button').find((b) => b.text().includes('加载下一页'))
    expect(nextBtn).toBeTruthy()
    await nextBtn!.trigger('click')
    await vi.waitFor(() => {
      expect(pageWrap.text()).toContain('b.md')
    })
    expect(pageWrap.text()).toContain('a.md')
  })

  it('shows network alert and cursor pagination on TracesView', async () => {
    const errWrap = mount(TracesView, {
      props: {
        api: makeApi({
          listTraces: vi.fn(async () => {
            throw new ApiError(0, '无法连接后端服务')
          }),
        }),
      },
    })
    await vi.waitFor(() => {
      expect(errWrap.get('[role="alert"]').text()).toContain('无法连接后端服务')
    })

    const listTraces = vi
      .fn()
      .mockResolvedValueOnce({
        items: [
          {
            trace_id: 'tr-1',
            query: 'q1',
            mode: 'hybrid_rerank',
            total_ms: 12.3,
            created_at: '2026-12-08T00:00:00Z',
          },
        ],
        next_cursor: 't2',
      })
      .mockResolvedValueOnce({
        items: [
          {
            trace_id: 'tr-2',
            query: 'q2',
            mode: 'hybrid',
            total_ms: 9.1,
            created_at: '2026-12-08T00:00:00Z',
          },
        ],
        next_cursor: null,
      })
    const pageWrap = mount(TracesView, { props: { api: makeApi({ listTraces }) } })
    await vi.waitFor(() => {
      expect(pageWrap.text()).toContain('q1')
    })
    const nextBtn = pageWrap.findAll('button').find((b) => b.text().includes('加载下一页'))
    expect(nextBtn).toBeTruthy()
    await nextBtn!.trigger('click')
    await vi.waitFor(() => {
      expect(pageWrap.text()).toContain('q2')
    })
    expect(pageWrap.text()).toContain('q1')
  })
})
