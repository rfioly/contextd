<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import type { ContextdApi } from '@/api/client'
import type { DiagnosticReport, DiagnosticReportSummary, DiagnosticStage } from '@/api/types'
import { useSettingsStore } from '@/stores/settings'

const props = defineProps<{ api?: ContextdApi }>()
const settings = useSettingsStore()
const router = useRouter()
const client = props.api ?? settings.client

const reports = ref<DiagnosticReportSummary[]>([])
const nextCursor = ref<string | null>(null)
const loading = ref(false)
const errorMsg = ref('')

const activeReport = ref<DiagnosticReport | null>(null)
const stageFilter = ref<'all' | DiagnosticStage>('all')

const stages: DiagnosticStage[] = ['ok', 'chunk_miss', 'recall_miss', 'rerank_drop', 'budget_drop']

const stageBars = computed(() => {
  if (!activeReport.value) return []
  const total = Math.max(1, activeReport.value.total_samples)
  const colors: Record<DiagnosticStage, string> = {
    ok: '#15803d',
    chunk_miss: '#dc2626',
    recall_miss: '#ea580c',
    rerank_drop: '#d97706',
    budget_drop: '#2563eb',
  }
  return stages.map((st) => {
    const count = activeReport.value?.stage_breakdown[st] ?? 0
    return {
      stage: st,
      count,
      pct: Math.round((count / total) * 100),
      color: colors[st],
    }
  })
})

const filteredSamples = computed(() => {
  if (!activeReport.value) return []
  if (stageFilter.value === 'all') return activeReport.value.samples
  return activeReport.value.samples.filter((s) => s.stage === stageFilter.value)
})

async function loadReports(append = false): Promise<void> {
  loading.value = true
  errorMsg.value = ''
  try {
    const page = await client.listDiagnosticReports(20, append ? nextCursor.value : null)
    reports.value = append ? [...reports.value, ...page.items] : page.items
    nextCursor.value = page.next_cursor
    const first = page.items[0]
    if (!activeReport.value && first) {
      await selectReport(first.report_id)
    }
  } catch (err) {
    errorMsg.value = err instanceof Error ? err.message : '加载诊断报告列表失败'
  } finally {
    loading.value = false
  }
}

async function selectReport(reportId: string): Promise<void> {
  errorMsg.value = ''
  try {
    activeReport.value = await client.getDiagnosticReport(reportId)
    stageFilter.value = 'all'
  } catch (err) {
    errorMsg.value = err instanceof Error ? err.message : '加载诊断报告详情失败'
  }
}

function replayInPlayground(query: string): void {
  const mode = activeReport.value?.mode ?? 'hybrid_rerank'
  settings.queueReplay(query, mode)
  void router.push('/playground')
}

onMounted(() => {
  if (settings.apiKey || props.api) {
    void loadReports(false)
  }
})
</script>

<template>
  <div class="stack-md">
    <div v-if="errorMsg" class="error-banner" role="alert">{{ errorMsg }}</div>

    <section class="card stack-sm">
      <div class="row-between">
        <strong>持久化诊断报告列表</strong>
        <button class="btn" type="button" :disabled="loading" @click="loadReports(false)">刷新</button>
      </div>
      <div v-if="reports.length === 0" style="color: var(--muted)">
        暂无持久化报告（可通过 `POST /v1/diagnostics/run` 生成）
      </div>
      <div v-else class="pill-list">
        <button
          v-for="rep in reports"
          :key="rep.report_id"
          class="btn"
          type="button"
          @click="selectReport(rep.report_id)"
        >
          {{ rep.dataset_name }} · {{ rep.mode }} ({{ rep.total_samples }} 样本 · PackHit
          {{ (rep.pack_hit_rate * 100).toFixed(1) }}%)
        </button>
      </div>
    </section>

    <template v-if="activeReport">
      <div class="grid-kpis">
        <div class="kpi">
          <div class="kpi-label">Recall@5</div>
          <div class="kpi-value mono">{{ activeReport.recall_at_5.toFixed(4) }}</div>
        </div>
        <div class="kpi">
          <div class="kpi-label">MRR</div>
          <div class="kpi-value mono">{{ activeReport.mrr.toFixed(4) }}</div>
        </div>
        <div class="kpi">
          <div class="kpi-label">NDCG@10</div>
          <div class="kpi-value mono">{{ activeReport.ndcg_at_10.toFixed(4) }}</div>
        </div>
        <div class="kpi">
          <div class="kpi-label">PackHitRate</div>
          <div class="kpi-value mono">{{ (activeReport.pack_hit_rate * 100).toFixed(1) }}%</div>
        </div>
      </div>

      <section class="card stack-sm">
        <strong>4 层错误归因分布</strong>
        <div class="stack-sm">
          <div v-for="bar in stageBars" :key="bar.stage" class="row-between">
            <span class="mono" style="width: 110px">{{ bar.stage }}</span>
            <div style="flex: 1; background: var(--neutral-bg); height: 12px; border-radius: 6px; overflow: hidden">
              <div :style="{ width: `${bar.pct}%`, height: '100%', background: bar.color }" />
            </div>
            <span class="mono" style="width: 80px; text-align: right">{{ bar.count }} ({{ bar.pct }}%)</span>
          </div>
        </div>

        <div class="pill-list" style="margin-top: 8px">
          <button
            data-testid="filter-all"
            class="btn"
            :class="{ 'btn-primary': stageFilter === 'all' }"
            type="button"
            @click="stageFilter = 'all'"
          >
            all ({{ activeReport.samples.length }})
          </button>
          <button
            v-for="bar in stageBars"
            :key="bar.stage"
            :data-testid="`filter-${bar.stage}`"
            class="btn"
            :class="{ 'btn-primary': stageFilter === bar.stage }"
            type="button"
            @click="stageFilter = bar.stage"
          >
            {{ bar.stage }} ({{ bar.count }})
          </button>
        </div>

        <table class="table" data-testid="samples-table">
          <thead>
            <tr>
              <th>sample_id</th>
              <th>stage</th>
              <th>query</th>
              <th>漏斗命中 (B/D/R/Rr/P)</th>
              <th>说明</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="s in filteredSamples" :key="s.sample_id">
              <td class="mono">{{ s.sample_id }}</td>
              <td>
                <span class="badge mono" :class="s.stage === 'ok' ? 'badge-ok' : 'badge-warn'">
                  {{ s.stage }}
                </span>
              </td>
              <td>{{ s.query }}</td>
              <td class="mono">
                {{ s.bm25_hit ? 'Y' : '-' }}/{{ s.dense_hit ? 'Y' : '-' }}/{{ s.rrf_hit ? 'Y' : '-' }}/{{
                  s.rerank_hit ? 'Y' : '-'
                }}/{{ s.packed_hit ? 'Y' : '-' }}
              </td>
              <td>{{ s.detail }}</td>
              <td>
                <button
                  :data-testid="`replay-${s.sample_id}`"
                  class="btn"
                  type="button"
                  @click="replayInPlayground(s.query)"
                >
                  复现 Query
                </button>
              </td>
            </tr>
          </tbody>
        </table>
      </section>
    </template>
  </div>
</template>
