import { createPinia, setActivePinia } from 'pinia'
import { mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'
import type { ContextdApi } from '@/api/client'
import type { DiagnosticReport } from '@/api/types'
import { useSettingsStore } from '@/stores/settings'
import DiagnosticsView from '@/views/DiagnosticsView.vue'

describe('DiagnosticsView', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
  })

  it('renders 4-layer breakdown, filters samples, and queues replay query', async () => {
    const report: DiagnosticReport = {
      dataset_name: 'fastapi_docs',
      split: 'test',
      mode: 'hybrid_rerank',
      top_k: 5,
      max_tokens: 500,
      total_samples: 3,
      recall_at_5: 0.6667,
      recall_at_10: 0.6667,
      mrr: 0.5,
      ndcg_at_10: 0.6,
      pack_hit_rate: 0.3333,
      stage_breakdown: { ok: 1, chunk_miss: 0, recall_miss: 1, rerank_drop: 0, budget_drop: 1 },
      avg_total_ms: 42.5,
      avg_packed_tokens: 410,
      samples: [
        {
          sample_id: 's1',
          query: 'How to use Depends',
          split: 'test',
          stage: 'ok',
          detail: 'packed',
          bm25_hit: true,
          dense_hit: true,
          rrf_hit: true,
          rerank_hit: true,
          packed_hit: true,
          first_hit_rank: 1,
          dropped_reason: null,
          trace_id: 't1',
        },
        {
          sample_id: 's2',
          query: 'BackgroundTasks usage',
          split: 'test',
          stage: 'recall_miss',
          detail: 'missed',
          bm25_hit: false,
          dense_hit: false,
          rrf_hit: false,
          rerank_hit: false,
          packed_hit: false,
          first_hit_rank: null,
          dropped_reason: null,
          trace_id: 't2',
        },
        {
          sample_id: 's3',
          query: 'OAuth2 password bearer',
          split: 'test',
          stage: 'budget_drop',
          detail: 'budget_exceeded',
          bm25_hit: true,
          dense_hit: true,
          rrf_hit: true,
          rerank_hit: true,
          packed_hit: false,
          first_hit_rank: 2,
          dropped_reason: 'budget_exceeded',
          trace_id: 't3',
        },
      ],
    }

    const api: ContextdApi = {
      readyz: vi.fn(),
      listDocuments: vi.fn(),
      createDocument: vi.fn(),
      getDocumentChunks: vi.fn(),
      deleteDocument: vi.fn(),
      retrieve: vi.fn(),
      listTraces: vi.fn(),
      getTrace: vi.fn(),
      listDiagnosticReports: vi.fn(async () => ({
        items: [
          {
            report_id: 'rep-1',
            dataset_name: 'fastapi_docs',
            split: 'test',
            mode: 'hybrid_rerank',
            total_samples: 3,
            pack_hit_rate: 0.3333,
            created_at: '2026-12-08T00:00:00Z',
          },
        ],
        next_cursor: null,
      })),
      getDiagnosticReport: vi.fn(async () => report),
      runDiagnostics: vi.fn(),
    }

    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/diagnostics', component: DiagnosticsView },
        { path: '/playground', component: { template: '<div>playground</div>' } },
      ],
    })
    await router.push('/diagnostics')
    await router.isReady()

    const wrapper = mount(DiagnosticsView, {
      props: { api },
      global: { plugins: [router] },
    })

    await vi.waitFor(() => {
      expect(wrapper.get('[data-testid="samples-table"]').text()).toContain('OAuth2 password bearer')
    })

    await wrapper.get('[data-testid="filter-budget_drop"]').trigger('click')
    const tableText = wrapper.get('[data-testid="samples-table"]').text()
    expect(tableText).toContain('OAuth2 password bearer')
    expect(tableText).not.toContain('How to use Depends')

    await wrapper.get('[data-testid="replay-s3"]').trigger('click')
    const store = useSettingsStore()
    expect(store.pendingReplayQuery).toBe('OAuth2 password bearer')
  })
})
