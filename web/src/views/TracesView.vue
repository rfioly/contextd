<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import type { ContextdApi } from '@/api/client'
import type { RetrievalTrace, TraceSummaryOut } from '@/api/types'
import { useSettingsStore } from '@/stores/settings'

const props = defineProps<{ api?: ContextdApi }>()
const settings = useSettingsStore()
const client = props.api ?? settings.client

const traces = ref<TraceSummaryOut[]>([])
const nextCursor = ref<string | null>(null)
const loading = ref(false)
const errorMsg = ref('')

const selectedIds = ref<string[]>([])
const detailCache = ref<Record<string, RetrievalTrace>>({})
const activeTraceId = ref<string>('')

const activeTrace = computed(() =>
  activeTraceId.value ? detailCache.value[activeTraceId.value] ?? null : null,
)

const diffPair = computed(() => {
  if (selectedIds.value.length !== 2) return null
  const idA = selectedIds.value[0]
  const idB = selectedIds.value[1]
  if (!idA || !idB) return null
  const a = detailCache.value[idA]
  const b = detailCache.value[idB]
  if (!a || !b) return null
  const setA = new Set(a.packed_chunks.map((p) => p.chunk.chunk_id))
  const setB = new Set(b.packed_chunks.map((p) => p.chunk.chunk_id))
  const shared = [...setA].filter((id) => setB.has(id))
  const onlyA = [...setA].filter((id) => !setB.has(id))
  const onlyB = [...setB].filter((id) => !setA.has(id))
  return { a, b, shared, onlyA, onlyB }
})

async function ensureDetail(traceId: string): Promise<void> {
  if (detailCache.value[traceId]) return
  const tr = await client.getTrace(traceId)
  detailCache.value = { ...detailCache.value, [traceId]: tr }
}

async function loadTraces(append = false): Promise<void> {
  loading.value = true
  errorMsg.value = ''
  try {
    const page = await client.listTraces(20, append ? nextCursor.value : null)
    traces.value = append ? [...traces.value, ...page.items] : page.items
    nextCursor.value = page.next_cursor
  } catch (err) {
    errorMsg.value = err instanceof Error ? err.message : '加载 Trace 列表失败'
  } finally {
    loading.value = false
  }
}

async function inspectTrace(traceId: string): Promise<void> {
  errorMsg.value = ''
  try {
    await ensureDetail(traceId)
    activeTraceId.value = traceId
  } catch (err) {
    errorMsg.value = err instanceof Error ? err.message : '读取 Trace 详情失败'
  }
}

async function toggleCompare(traceId: string): Promise<void> {
  if (selectedIds.value.includes(traceId)) {
    selectedIds.value = selectedIds.value.filter((id) => id !== traceId)
    return
  }
  const next = [...selectedIds.value, traceId].slice(-2)
  selectedIds.value = next
  try {
    await Promise.all(next.map((id) => ensureDetail(id)))
  } catch (err) {
    errorMsg.value = err instanceof Error ? err.message : '加载对比 Trace 失败'
  }
}

onMounted(() => {
  if (settings.apiKey || props.api) {
    void loadTraces(false)
  }
})
</script>

<template>
  <div class="stack-md">
    <div v-if="errorMsg" class="error-banner" role="alert">{{ errorMsg }}</div>

    <div class="grid-2">
      <section class="card stack-sm">
        <div class="row-between">
          <strong>历史检索 Trace（勾选两条可对比）</strong>
          <button class="btn" type="button" :disabled="loading" @click="loadTraces(false)">刷新</button>
        </div>
        <div v-if="traces.length === 0" style="color: var(--muted)">暂无 Trace 记录</div>
        <table v-else class="table">
          <thead>
            <tr>
              <th>对比</th>
              <th>mode</th>
              <th>query</th>
              <th>耗时</th>
              <th>详情</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="tr in traces" :key="tr.trace_id">
              <td>
                <input
                  type="checkbox"
                  :checked="selectedIds.includes(tr.trace_id)"
                  @change="toggleCompare(tr.trace_id)"
                />
              </td>
              <td class="mono">{{ tr.mode }}</td>
              <td>{{ tr.query }}</td>
              <td class="mono">{{ tr.total_ms.toFixed(1) }}ms</td>
              <td>
                <button class="btn" type="button" @click="inspectTrace(tr.trace_id)">查看</button>
              </td>
            </tr>
          </tbody>
        </table>
        <button v-if="nextCursor" class="btn" type="button" :disabled="loading" @click="loadTraces(true)">
          加载下一页
        </button>
      </section>

      <section class="card stack-sm">
        <template v-if="diffPair">
          <strong>并排对比（Diff）</strong>
          <table class="table mono">
            <thead>
              <tr>
                <th>指标</th>
                <th>A: {{ diffPair.a.mode }}</th>
                <th>B: {{ diffPair.b.mode }}</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>trace_id</td>
                <td>{{ diffPair.a.trace_id.slice(0, 10) }}</td>
                <td>{{ diffPair.b.trace_id.slice(0, 10) }}</td>
              </tr>
              <tr>
                <td>总耗时</td>
                <td>{{ (diffPair.a.stage_timings_ms.total_ms ?? 0).toFixed(2) }} ms</td>
                <td>{{ (diffPair.b.stage_timings_ms.total_ms ?? 0).toFixed(2) }} ms</td>
              </tr>
              <tr>
                <td>打包 Tokens</td>
                <td>{{ diffPair.a.token_stats.packed_tokens_total }}</td>
                <td>{{ diffPair.b.token_stats.packed_tokens_total }}</td>
              </tr>
              <tr>
                <td>命中 / 丢弃</td>
                <td>{{ diffPair.a.packed_chunks.length }} / {{ diffPair.a.dropped_chunks.length }}</td>
                <td>{{ diffPair.b.packed_chunks.length }} / {{ diffPair.b.dropped_chunks.length }}</td>
              </tr>
            </tbody>
          </table>
          <div class="pill-list">
            <span class="badge badge-ok">共同命中: {{ diffPair.shared.length }}</span>
            <span class="badge badge-neutral">仅 A 命中: {{ diffPair.onlyA.length }}</span>
            <span class="badge badge-warn">仅 B 命中: {{ diffPair.onlyB.length }}</span>
          </div>
        </template>

        <template v-else-if="activeTrace">
          <strong>Trace 详情 · {{ activeTrace.trace_id }}</strong>
          <div class="pill-list">
            <span class="badge badge-neutral mono">mode={{ activeTrace.mode }}</span>
            <span class="badge badge-neutral mono">top_k={{ activeTrace.top_k }}</span>
            <span class="badge badge-neutral mono">max_tokens={{ activeTrace.max_tokens }}</span>
          </div>
          <div>
            sparse={{ activeTrace.sparse_candidates.length }},
            dense={{ activeTrace.dense_candidates.length }},
            fused={{ activeTrace.fused_candidates.length }},
            reranked={{ activeTrace.reranked_candidates.length }}
          </div>
          <div class="stack-sm">
            <div v-for="p in activeTrace.packed_chunks" :key="p.chunk.chunk_id" class="badge badge-ok mono">
              #{{ p.rank }} {{ p.citation }} ({{ p.score.toFixed(4) }})
            </div>
          </div>
        </template>

        <div v-else style="color: var(--muted)">
          勾选两条 Trace 查看并排对比，或点击「查看」检查单条瀑布流。
        </div>
      </section>
    </div>
  </div>
</template>
