import { ref } from 'vue'
import { defineStore } from 'pinia'
import { ContextdClient } from '@/api/client'
import type { RetrievalMode } from '@/api/types'

const STORAGE_KEY = 'contextd.apiKey'

export const useSettingsStore = defineStore('settings', () => {
  const savedKey = typeof window !== 'undefined' ? window.localStorage.getItem(STORAGE_KEY) ?? '' : ''
  const apiKey = ref<string>(savedKey)
  const readyState = ref<'unknown' | 'ok' | 'degraded'>('unknown')
  const readyDetail = ref<string>('未检测')
  const pendingReplayQuery = ref<string>('')
  const pendingReplayMode = ref<RetrievalMode>('hybrid_rerank')

  const client = new ContextdClient(() => apiKey.value)

  function setApiKey(nextKey: string): void {
    apiKey.value = nextKey.trim()
    if (typeof window !== 'undefined') {
      window.localStorage.setItem(STORAGE_KEY, apiKey.value)
    }
  }

  async function refreshReadyz(): Promise<void> {
    try {
      const res = await client.readyz()
      readyState.value = res.checks.database.ok ? 'ok' : 'degraded'
      readyDetail.value = res.checks.database.detail
    } catch (err) {
      readyState.value = 'degraded'
      readyDetail.value = err instanceof Error ? err.message : '连接失败'
    }
  }

  function queueReplay(query: string, mode: RetrievalMode = 'hybrid_rerank'): void {
    pendingReplayQuery.value = query
    pendingReplayMode.value = mode
  }

  function consumeReplay(): { query: string; mode: RetrievalMode } | null {
    if (!pendingReplayQuery.value) return null
    const out = {
      query: pendingReplayQuery.value,
      mode: pendingReplayMode.value,
    }
    pendingReplayQuery.value = ''
    return out
  }

  return {
    apiKey,
    readyState,
    readyDetail,
    pendingReplayQuery,
    pendingReplayMode,
    client,
    setApiKey,
    refreshReadyz,
    queueReplay,
    consumeReplay,
  }
})
