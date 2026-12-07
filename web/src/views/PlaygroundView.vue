<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import type { ContextdApi } from '@/api/client'
import type { DroppedReason, RetrievalMode, RetrieveResponse } from '@/api/types'
import { useSettingsStore } from '@/stores/settings'

const props = defineProps<{ api?: ContextdApi }>()
const settings = useSettingsStore()
const client = props.api ?? settings.client

const query = ref('')
const mode = ref<RetrievalMode>('hybrid_rerank')
const topK = ref(5)
const maxTokens = ref(1500)
const dedupThreshold = ref(0.75)

const running = ref(false)
const errorMsg = ref('')
const result = ref<RetrieveResponse | null>(null)
const copiedTrace = ref(false)
const copiedContext = ref(false)

const timingEntries = computed(() => {
  if (!result.value) return []
  const colors: Record<string, string> = {
    sparse_ms: '#2563eb',
    embed_ms: '#7c3aed',
    dense_ms: '#0891b2',
    fusion_ms: '#0d9488',
    rerank_ms: '#d97706',
    pack_ms: '#16a34a',
  }
  const entries = Object.entries(result.value.stage_timings_ms).filter(
    ([k, v]) => k !== 'total_ms' && v >= 0,
  )
  const sum = entries.reduce((acc, [, v]) => acc + v, 0) || 1
  return entries.map(([stage, ms]) => ({
    stage,
    ms,
    pct: Math.max(4, Math.round((ms / sum) * 100)),
    color: colors[stage] ?? '#64748b',
  }))
})

function reasonBadgeClass(reason: DroppedReason): string {
  if (reason === 'duplicate') return 'badge-neutral'
  if (reason === 'budget_exceeded') return 'badge-warn'
  return 'badge-err'
}

async function runQuery(): Promise<void> {
  if (!query.value.trim()) {
    errorMsg.value = '请输入检索查询文本'
    return
  }
  running.value = true
  errorMsg.value = ''
  try {
    result.value = await client.retrieve({
      query: query.value.trim(),
      mode: mode.value,
      top_k: topK.value,
      max_tokens: maxTokens.value,
      dedup_threshold: dedupThreshold.value,
    })
  } catch (err) {
    errorMsg.value = err instanceof Error ? err.message : '检索失败'
  } finally {
    running.value = false
  }
}

async function copyText(text: string, which: 'trace' | 'context'): Promise<void> {
  if (typeof navigator !== 'undefined' && navigator.clipboard) {
    await navigator.clipboard.writeText(text)
  }
  if (which === 'trace') {
    copiedTrace.value = true
    window.setTimeout(() => {
      copiedTrace.value = false
    }, 1200)
  } else {
    copiedContext.value = true
    window.setTimeout(() => {
      copiedContext.value = false
    }, 1200)
  }
}

onMounted(() => {
  const replay = settings.consumeReplay()
  if (replay) {
    query.value = replay.query
    mode.value = replay.mode
  }
})
</script>

<template>
  <div class="stack-md">
    <section class="card stack-sm">
      <strong>在线检索与瀑布流诊断（Query Playground &amp; Waterfall）</strong>
      <div class="row-between">
        <input
          v-model="query"
          data-testid="playground-query-input"
          class="input"
          placeholder="输入技术问题或关键词，例如：Nebula internal port 409"
          style="flex: 1; min-width: 260px"
          @keyup.enter="runQuery"
        />
        <select v-model="mode" data-testid="playground-mode-select" class="select">
          <option value="bm25_only">bm25_only</option>
          <option value="dense_only">dense_only</option>
          <option value="hybrid">hybrid</option>
          <option value="hybrid_rerank">hybrid_rerank</option>
        </select>
        <label>
          top_k:
          <input v-model.number="topK" class="input" type="number" min="1" max="50" style="width: 68px" />
        </label>
        <label>
          max_tokens ({{ maxTokens }}):
          <input
            v-model.number="maxTokens"
            data-testid="playground-max-tokens"
            type="range"
            min="50"
            max="4000"
            step="10"
          />
          <input v-model.number="maxTokens" class="input" type="number" min="1" max="32000" style="width: 80px" />
        </label>
        <label>
          dedup ({{ dedupThreshold }}):
          <input v-model.number="dedupThreshold" type="range" min="0" max="1" step="0.05" />
        </label>
        <button
          data-testid="playground-run-btn"
          class="btn btn-primary"
          type="button"
          :disabled="running"
          @click="runQuery"
        >
          {{ running ? '检索中...' : '执行检索' }}
        </button>
      </div>
    </section>

    <div v-if="errorMsg" data-testid="playground-error" class="error-banner" role="alert">
      {{ errorMsg }}
    </div>

    <template v-if="result">
      <div class="grid-kpis">
        <div class="kpi">
          <div class="kpi-label">总耗时</div>
          <div class="kpi-value mono">{{ (result.stage_timings_ms.total_ms ?? 0).toFixed(2) }} ms</div>
        </div>
        <div class="kpi">
          <div class="kpi-label">Token 压缩（候选 → 打包）</div>
          <div class="kpi-value mono">
            {{ result.token_stats.candidate_tokens_total }} → {{ result.token_stats.packed_tokens_total }}
          </div>
          <div class="kpi-label">
            节省 {{ result.token_stats.saved_tokens }} tok · 留存比
            {{ (result.token_stats.compression_ratio * 100).toFixed(1) }}%
          </div>
        </div>
        <div class="kpi">
          <div class="kpi-label">命中 / 丢弃块数</div>
          <div class="kpi-value mono">
            {{ result.packed_chunks.length }} / {{ result.dropped_chunks.length }}
          </div>
        </div>
        <div class="kpi">
          <div class="kpi-label">Trace ID</div>
          <div class="row-between" style="margin-top: 4px">
            <span class="mono" style="font-size: 12px">{{ result.trace_id }}</span>
            <button class="btn" type="button" @click="copyText(result.trace_id, 'trace')">
              {{ copiedTrace ? '已复制' : '复制' }}
            </button>
          </div>
        </div>
      </div>

      <section class="card">
        <strong>阶段耗时分布</strong>
        <div class="timing-bar">
          <div
            v-for="seg in timingEntries"
            :key="seg.stage"
            :style="{ width: `${seg.pct}%`, background: seg.color }"
            :title="`${seg.stage}: ${seg.ms}ms`"
          />
        </div>
        <div class="pill-list">
          <span v-for="seg in timingEntries" :key="seg.stage" class="badge badge-neutral mono">
            {{ seg.stage }}: {{ seg.ms }}ms
          </span>
        </div>
      </section>

      <div class="grid-2">
        <section class="card stack-sm" data-testid="included-panel">
          <div class="row-between">
            <strong>已选入候选（Included）</strong>
            <span class="badge badge-ok">{{ result.packed_chunks.length }}</span>
          </div>
          <div v-if="result.packed_chunks.length === 0" style="color: var(--muted)">无选入片段</div>
          <article
            v-for="item in result.packed_chunks"
            :key="item.chunk.chunk_id"
            class="card"
            style="border-left: 4px solid var(--ok); padding: 10px"
          >
            <div class="row-between">
              <span class="mono" style="font-size: 12px; font-weight: 600">
                #{{ item.rank }} {{ item.citation }}
              </span>
              <span class="badge badge-ok mono">score {{ item.score.toFixed(4) }}</span>
            </div>
            <div class="pill-list" style="margin-top: 6px">
              <span
                v-for="(val, sName) in item.stage_scores"
                :key="sName"
                class="badge badge-neutral mono"
              >
                {{ sName }}={{ val.toFixed(4) }}
              </span>
              <span class="badge badge-neutral mono">{{ item.chunk.token_count }} tok</span>
            </div>
            <pre class="chunk-pre">{{ item.chunk.content }}</pre>
          </article>
        </section>

        <section class="card stack-sm" data-testid="dropped-panel">
          <div class="row-between">
            <strong>已丢弃候选（Dropped）</strong>
            <span class="badge badge-warn">{{ result.dropped_chunks.length }}</span>
          </div>
          <div v-if="result.dropped_chunks.length === 0" style="color: var(--muted)">无丢弃候选</div>
          <article
            v-for="drop in result.dropped_chunks"
            :key="drop.chunk_id"
            class="card"
            style="border-left: 4px solid var(--warn); padding: 10px"
          >
            <div class="row-between">
              <span class="mono" style="font-size: 12px">
                {{ drop.source_path }}
                {{ drop.heading_path.length ? `· ${drop.heading_path.join(' > ')}` : '' }}
              </span>
              <span class="badge mono" :class="reasonBadgeClass(drop.reason)">{{ drop.reason }}</span>
            </div>
            <div class="pill-list" style="margin-top: 6px">
              <span class="badge badge-neutral mono">score={{ drop.score.toFixed(4) }}</span>
              <span class="badge badge-neutral mono">{{ drop.token_count }} tok</span>
            </div>
          </article>
        </section>
      </div>

      <section class="card stack-sm">
        <div class="row-between">
          <strong>最终上下文装配输出（Context Preview）</strong>
          <button class="btn" type="button" @click="copyText(result.context_text, 'context')">
            {{ copiedContext ? '已复制' : '复制 Context' }}
          </button>
        </div>
        <pre class="chunk-pre">{{ result.context_text || '(空)' }}</pre>
      </section>
    </template>
  </div>
</template>
