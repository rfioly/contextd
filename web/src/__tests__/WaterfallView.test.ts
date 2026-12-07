import { createPinia, setActivePinia } from 'pinia'
import { mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { ContextdApi } from '@/api/client'
import type { RetrieveResponse } from '@/api/types'
import PlaygroundView from '@/views/PlaygroundView.vue'

function makeMockApi(override?: Partial<ContextdApi>): ContextdApi {
  const sampleRes: RetrieveResponse = {
    trace_id: 'tr-wf-1',
    mode: 'hybrid_rerank',
    context_text: '[a.md | #1 | chars 0..10]\nhello',
    packed_chunks: [
      {
        chunk: {
          chunk_id: 'c1',
          doc_id: 'd1',
          tenant_id: 't1',
          source_path: 'a.md',
          chunk_index: 0,
          heading_path: ['Intro'],
          content: 'hello world',
          start_char: 0,
          end_char: 11,
          token_count: 10,
          metadata: {},
        },
        rank: 1,
        score: 0.91,
        citation: '[a.md | Intro | chars 0..11]',
        stage_scores: { sparse: 1.5, dense: 0.88, rrf: 0.03, rerank: 0.91 },
      },
    ],
    dropped_chunks: [
      {
        chunk_id: 'c2',
        doc_id: 'd1',
        source_path: 'a.md',
        heading_path: ['Dup'],
        score: 0.7,
        token_count: 15,
        reason: 'duplicate',
      },
      {
        chunk_id: 'c3',
        doc_id: 'd1',
        source_path: 'b.md',
        heading_path: ['Budget'],
        score: 0.5,
        token_count: 90,
        reason: 'budget_exceeded',
      },
      {
        chunk_id: 'c4',
        doc_id: 'd1',
        source_path: 'c.md',
        heading_path: ['Low'],
        score: 0.1,
        token_count: 12,
        reason: 'below_score_threshold',
      },
    ],
    stage_timings_ms: { sparse_ms: 5, embed_ms: 20, dense_ms: 4, rerank_ms: 30, pack_ms: 1, total_ms: 60 },
    token_stats: {
      candidate_tokens_total: 127,
      packed_tokens_total: 10,
      saved_tokens: 117,
      compression_ratio: 0.0787,
    },
  }
  return {
    readyz: vi.fn(),
    listDocuments: vi.fn(),
    createDocument: vi.fn(),
    getDocumentChunks: vi.fn(),
    deleteDocument: vi.fn(),
    retrieve: vi.fn(async () => sampleRes),
    listTraces: vi.fn(),
    getTrace: vi.fn(),
    listDiagnosticReports: vi.fn(),
    getDiagnosticReport: vi.fn(),
    runDiagnostics: vi.fn(),
    ...override,
  }
}

describe('PlaygroundView Waterfall', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
  })

  it('renders included chunks and all three dropped_reason badges', async () => {
    const api = makeMockApi()
    const wrapper = mount(PlaygroundView, { props: { api } })

    await wrapper.get('[data-testid="playground-query-input"]').setValue('hello')
    await wrapper.get('[data-testid="playground-run-btn"]').trigger('click')
    await vi.waitFor(() => {
      expect(wrapper.get('[data-testid="included-panel"]').text()).toContain('hello world')
    })

    const droppedText = wrapper.get('[data-testid="dropped-panel"]').text()
    expect(droppedText).toContain('duplicate')
    expect(droppedText).toContain('budget_exceeded')
    expect(droppedText).toContain('below_score_threshold')
  })

  it('displays error banner when retrieve rejects', async () => {
    const api = makeMockApi({
      retrieve: vi.fn(async () => {
        throw new Error('鉴权失败 (401): bad token')
      }),
    })
    const wrapper = mount(PlaygroundView, { props: { api } })

    await wrapper.get('[data-testid="playground-query-input"]').setValue('hello')
    await wrapper.get('[data-testid="playground-run-btn"]').trigger('click')
    await vi.waitFor(() => {
      expect(wrapper.get('[data-testid="playground-error"]').text()).toContain('401')
    })
  })
})
